"""Transactional, idempotent BMB1 persistence and global durable ACK."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import UTC, datetime

from sqlalchemy import func, select, text

from backend.app.models.bmcu_binary import (
    REHYDRATE_KINDS_SQL,
    BMCUBinaryAlarmOutbox,
    BMCUBinaryBoot,
    BMCUBinaryControlResult,
    BMCUBinaryDevice,
    BMCUBinaryDiagnostic,
    BMCUBinaryLink,
    BMCUBinaryLog,
    BMCUBinaryLossRange,
    BMCUBinaryRecord,
)

from .alarms import alarm_delivery, make_alarm
from .bmcu_decoder import (
    FULL_STATUS_COUNTERS,
    FULL_STATUS_GLOBAL,
    BMCUEvent,
    BMCUFullStatusRecord,
    BMCUHello,
    BMCUStatus,
    decode_semantic,
    decode_wire_frame,
    status_from_full_status,
    validate_alpha3_wire_frame,
)
from .constants import Flag, MessageType, RecordType, StateField
from .errors import InvalidBMCUFrame, InvalidTransportDrop
from .framing import Frame
from .messages import ControlResult, Hello, PicoLog, TransportDrop, decode_bmcu_frame
from .storage_keys import advance_contiguous_with_losses, u64_decimal, u64_hex

logger = logging.getLogger(__name__)


def _log_motion_fault(device_id: str, link_index: int, event: BMCUEvent) -> None:
    """Put a channel's motion-fault transitions in the journal.

    ``journalctl -u bambuddy`` is this deployment's primary source of truth,
    and it said nothing about motion_fault at all: on 2026-08-07 a channel-1
    fault latched at 21:31 and stayed set through two feed pauses six hours
    later, and finding it meant hand-decoding stored frames. The BMCU had been
    reporting it the whole time.

    Set is logged at WARNING and clear at INFO — the firmware's own severities
    are inverted here (set arrives as `error`, clear as `notice`), and grepping
    for the fault should not depend on knowing that.
    """
    if event.record_type != RecordType.STATE_CHANGE or event.field != StateField.MOTION_FAULT:
        return
    line = "[BMCU] motion_fault %s on %s link %s slot %s (%s -> %s)"
    args = (
        "SET" if event.value else "cleared",
        device_id,
        link_index,
        event.slot,
        event.previous_value,
        event.value,
    )
    if event.value:
        logger.warning(line, *args)
    else:
        logger.info(line, *args)


# Realtime per-link values live only in BMCUStatus (kind 2). Historically any
# decoded frame overwrote current_state, so the EVENT flood (~37:1) erased the
# status snapshot within milliseconds. Set to "0" to restore that last-frame-wins
# behaviour if firmware ever carries realtime data in a non-STATUS kind.
_STRICT_STATE = os.getenv("BAMBUDDY_BMCU_STRICT_STATUS_STATE", "1") != "0"
# Rebuild the realtime view from FULL_STATUS GLOBAL/COUNTERS records when the
# bridge sends no STATUS. Set to "0" to leave the view frozen at the last real
# STATUS frame instead.
_FULL_STATUS_STATE = os.getenv("BAMBUDDY_BMCU_FULL_STATUS_STATE", "1") != "0"
_REHYDRATE_SCAN_LIMIT = 500
# Contiguous drop reports are merged into one stored range; set to "0" to keep
# one row per report.
_MERGE_LOSS_RANGES = os.getenv("BAMBUDDY_BMCU_MERGE_LOSS_RANGES", "1") != "0"


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class BinaryPersistence:
    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory
        self.current_state = {}
        self.current_state_seen = {}
        # Newest GLOBAL record and newest COUNTERS payload per link, paired by
        # snapshot id to rebuild a STATUS view. See _absorb_full_status.
        self.full_status_global = {}
        self.full_status_counters = {}
        self.last_event = {}
        self.last_event_seen = {}
        self.last_hello = {}
        self.rehydrated_boot_ids = {}
        # There is no BMCU boot id on the wire or in the schema; this monotonic
        # counter of observed BMCU HELLO frames is the honest stand-in.
        self.bmcu_hello_epoch = {}
        self._hello_lock = asyncio.Lock()

    async def register_hello(self, hello: Hello, boot_id: int) -> int:
        async with self._hello_lock:
            watermark = await self._register_hello_unlocked(hello, boot_id)
            # A new TCP session must receive a new, non-replayed STATUS before
            # safety monitoring can use it. Historical/retransmitted frames
            # may be persisted, but do not make the live view fresh.
            for values in (
                self.current_state,
                self.current_state_seen,
                self.full_status_global,
                self.full_status_counters,
            ):
                for key in [key for key in values if key[0] == hello.device_id]:
                    values.pop(key, None)
            return watermark

    async def _register_hello_unlocked(self, hello: Hello, boot_id: int) -> int:
        now = _utcnow()
        boot_key = u64_hex(boot_id)
        current_range = next((item for item in hello.replay_ranges if item.pico_boot_id == boot_id), None)
        if current_range is None:
            raise ValueError("HELLO replay table omits current boot")
        async with self._session_factory() as db:
            row = (
                await db.execute(select(BMCUBinaryDevice).where(BMCUBinaryDevice.device_id == hello.device_id))
            ).scalar_one_or_none()
            if row is None:
                row = BMCUBinaryDevice(
                    device_id=hello.device_id,
                    firmware=hello.firmware,
                    pico_boot_id=boot_key,
                    first_seen_at=now,
                    last_seen_at=now,
                    last_ack_sequence=u64_decimal(max(0, current_range.oldest_available_sequence - 1)),
                    oldest_available_sequence=u64_decimal(current_range.oldest_available_sequence),
                    newest_available_sequence=u64_decimal(current_range.newest_available_sequence),
                )
                db.add(row)
            else:
                if row.pico_boot_id != boot_key:
                    row.last_ack_sequence = u64_decimal(max(0, current_range.oldest_available_sequence - 1))
                row.firmware, row.pico_boot_id, row.last_seen_at = hello.firmware, boot_key, now
                row.oldest_available_sequence = u64_decimal(current_range.oldest_available_sequence)
                row.newest_available_sequence = u64_decimal(current_range.newest_available_sequence)
            current_boot = None
            existing_links = {
                item.link_index: item
                for item in (
                    await db.execute(select(BMCUBinaryLink).where(BMCUBinaryLink.device_id == hello.device_id))
                ).scalars()
            }
            for link in hello.links:
                stored = existing_links.get(link.link_index)
                if stored is None:
                    db.add(
                        BMCUBinaryLink(
                            device_id=hello.device_id,
                            link_index=link.link_index,
                            link_id=link.link_id,
                        )
                    )
                else:
                    stored.link_id = link.link_id
            for replay_range in hello.replay_ranges:
                replay_key = u64_hex(replay_range.pico_boot_id)
                replay_boot = (
                    await db.execute(
                        select(BMCUBinaryBoot).where(
                            BMCUBinaryBoot.device_id == hello.device_id,
                            BMCUBinaryBoot.pico_boot_id == replay_key,
                        )
                    )
                ).scalar_one_or_none()
                if replay_boot is None:
                    floor = max(0, replay_range.oldest_available_sequence - 1)
                    replay_boot = BMCUBinaryBoot(
                        device_id=hello.device_id,
                        pico_boot_id=replay_key,
                        last_ack_sequence=u64_decimal(floor),
                        oldest_available_sequence=u64_decimal(replay_range.oldest_available_sequence),
                        newest_available_sequence=u64_decimal(replay_range.newest_available_sequence),
                        first_seen_at=now,
                        last_seen_at=now,
                    )
                    db.add(replay_boot)
                else:
                    floor = max(0, replay_range.oldest_available_sequence - 1)
                    if int(replay_boot.last_ack_sequence) < floor:
                        replay_boot.last_ack_sequence = u64_decimal(floor)
                    replay_boot.oldest_available_sequence = u64_decimal(replay_range.oldest_available_sequence)
                    replay_boot.newest_available_sequence = u64_decimal(replay_range.newest_available_sequence)
                    replay_boot.last_seen_at = now
                if replay_range.pico_boot_id == boot_id:
                    current_boot = replay_boot
            await db.commit()
            assert current_boot is not None
            return int(current_boot.last_ack_sequence)

    async def _store_loss_range(self, db, device_id, boot_key, sequence_key, drop, now) -> None:
        """Record one reported gap, extending the adjacent stored range when the
        two touch.

        The bridge reports gaps at 3-4 message granularity several times a
        second, and consecutive reports are usually contiguous, so one row per
        report grew the table by ~20k rows an hour for no added information.
        Merging touching ranges is lossless: the union of the sequences is
        identical, which is all the ACK watermark computation reads.
        """
        first, last = drop.first_sequence, drop.last_sequence
        if _MERGE_LOSS_RANGES:
            previous = (
                await db.execute(
                    select(BMCUBinaryLossRange)
                    .where(
                        BMCUBinaryLossRange.device_id == device_id,
                        BMCUBinaryLossRange.pico_boot_id == boot_key,
                        BMCUBinaryLossRange.reason == drop.reason,
                    )
                    .order_by(BMCUBinaryLossRange.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if previous is not None and int(previous.last_sequence) + 1 >= first > int(previous.first_sequence):
                stored_last = int(previous.last_sequence)
                if last > stored_last:
                    # Count only what this report adds beyond the stored range,
                    # so an overlapping re-report cannot inflate the total.
                    added = min(drop.count, last - max(stored_last, first - 1))
                    previous.dropped_count = u64_decimal(int(previous.dropped_count) + added)
                    previous.last_sequence = u64_decimal(last)
                previous.recorded_at = now
                return
        db.add(
            BMCUBinaryLossRange(
                device_id=device_id,
                pico_boot_id=boot_key,
                report_sequence=sequence_key,
                first_sequence=u64_decimal(first),
                last_sequence=u64_decimal(last),
                dropped_count=u64_decimal(drop.count),
                reason=drop.reason,
                recorded_at=now,
            )
        )

    async def persist(self, device_id: str, frame: Frame) -> int:
        """Commit one durable record and return the global contiguous watermark."""
        sequence = frame.header.transport_sequence
        if sequence <= 0:
            raise ValueError("durable record requires nonzero transport sequence")
        now = _utcnow()
        boot_key = u64_hex(frame.header.pico_boot_id)
        sequence_key = u64_decimal(sequence)
        semantic = None
        received_at_us = None
        wire = None
        bmcu = None
        alarm_queued = False
        live_record = False
        if frame.header.message_type == MessageType.BMCU_FRAME:
            embedded = decode_bmcu_frame(frame.payload, validate_alpha3_wire_frame)
            received_at_us, wire = embedded.received_at_us, embedded.wire_bytes
            bmcu = decode_wire_frame(wire)
            semantic = decode_semantic(bmcu)
        log = PicoLog.decode(frame.payload) if frame.header.message_type == MessageType.PICO_LOG else None
        drop = TransportDrop.decode(frame.payload) if frame.header.message_type == MessageType.TRANSPORT_DROP else None
        if drop and drop.first_sequence != sequence:
            raise InvalidTransportDrop("TRANSPORT_DROP header sequence must equal first dropped sequence")

        async with self._session_factory() as db:
            device = (
                await db.execute(select(BMCUBinaryDevice).where(BMCUBinaryDevice.device_id == device_id))
            ).scalar_one()
            boot = (
                await db.execute(
                    select(BMCUBinaryBoot).where(
                        BMCUBinaryBoot.device_id == device_id,
                        BMCUBinaryBoot.pico_boot_id == boot_key,
                    )
                )
            ).scalar_one_or_none()
            if boot is None:
                boot = BMCUBinaryBoot(
                    device_id=device_id,
                    pico_boot_id=boot_key,
                    last_ack_sequence="00000000000000000000",
                    oldest_available_sequence="00000000000000000000",
                    newest_available_sequence=u64_decimal(sequence),
                    first_seen_at=now,
                    last_seen_at=now,
                )
                db.add(boot)
                await db.flush()
            reported_newest = max(sequence, drop.last_sequence if drop else sequence)
            if device.pico_boot_id == boot_key:
                if reported_newest > int(boot.newest_available_sequence):
                    boot.newest_available_sequence = u64_decimal(reported_newest)
                if reported_newest > int(device.newest_available_sequence):
                    device.newest_available_sequence = u64_decimal(reported_newest)
            elif drop and drop.last_sequence > int(boot.newest_available_sequence):
                raise InvalidTransportDrop("TRANSPORT_DROP exceeds HELLO advertised range")
            existing = (
                await db.execute(
                    select(BMCUBinaryRecord.id).where(
                        BMCUBinaryRecord.device_id == device_id,
                        BMCUBinaryRecord.pico_boot_id == boot_key,
                        BMCUBinaryRecord.transport_sequence == sequence_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                live_record = device.pico_boot_id == boot_key and not (frame.header.flags & Flag.REPLAY)
                db.add(
                    BMCUBinaryRecord(
                        device_id=device_id,
                        pico_boot_id=boot_key,
                        transport_sequence=sequence_key,
                        link_index=frame.header.link_index,
                        flags=frame.header.flags,
                        message_type=frame.header.message_type,
                        received_at_us=u64_decimal(received_at_us) if received_at_us is not None else None,
                        server_received_at=now,
                        bmcu_version=bmcu.version if bmcu else None,
                        bmcu_kind=bmcu.kind if bmcu else None,
                        bmcu_sequence=bmcu.sequence if bmcu else None,
                        raw_payload=frame.payload,
                        raw_bmcu_frame=wire,
                    )
                )
                # Historical replay remains in the log, but is not a current
                # alarm and must not wake a user after reconnection.
                alarm = make_alarm(device_id, frame, semantic, now) if live_record else None
                if alarm is not None and await db.get(BMCUBinaryAlarmOutbox, alarm.event_id) is None:
                    db.add(alarm)
                    alarm_queued = True
                if frame.header.message_type == MessageType.PICO_DIAGNOSTIC:
                    db.add(
                        BMCUBinaryDiagnostic(
                            device_id=device_id,
                            pico_boot_id=boot_key,
                            transport_sequence=sequence_key,
                            recorded_at=now,
                            payload=frame.payload,
                        )
                    )
                if log:
                    db.add(
                        BMCUBinaryLog(
                            device_id=device_id,
                            pico_boot_id=boot_key,
                            transport_sequence=sequence_key,
                            log_sequence=u64_decimal(log.log_sequence),
                            uptime_ms=u64_decimal(log.uptime_ms),
                            severity=log.severity,
                            component=log.component,
                            message=log.message,
                            detail=log.detail,
                            recorded_at=now,
                        )
                    )
                if drop and drop.first_sequence:
                    await self._store_loss_range(db, device_id, boot_key, sequence_key, drop, now)
                await db.flush()

            watermark = int(boot.last_ack_sequence)
            sequences = (
                await db.execute(
                    select(BMCUBinaryRecord.transport_sequence)
                    .where(
                        BMCUBinaryRecord.device_id == device_id,
                        BMCUBinaryRecord.pico_boot_id == boot_key,
                        BMCUBinaryRecord.transport_sequence > u64_decimal(watermark),
                    )
                    .order_by(BMCUBinaryRecord.transport_sequence)
                )
            ).scalars()
            losses = (
                await db.execute(
                    select(
                        BMCUBinaryLossRange.first_sequence,
                        BMCUBinaryLossRange.last_sequence,
                    ).where(
                        BMCUBinaryLossRange.device_id == device_id,
                        BMCUBinaryLossRange.pico_boot_id == boot_key,
                        BMCUBinaryLossRange.last_sequence > u64_decimal(watermark),
                    )
                )
            ).all()
            watermark = advance_contiguous_with_losses(watermark, sequences, losses)
            boot.last_ack_sequence = u64_decimal(watermark)
            boot.last_seen_at = now
            if device.pico_boot_id == boot_key:
                device.last_ack_sequence = u64_decimal(watermark)
            device.last_seen_at = now
            await db.commit()

        if alarm_queued:
            alarm_delivery.wake()
        if live_record:
            self.apply_semantic(device_id, frame, semantic, received_at_us)
        return watermark

    def apply_semantic(self, device_id, frame, semantic, received_at_us) -> None:
        """Apply a committed record to the shared live view."""
        if semantic is not None and received_at_us is not None:
            key = (device_id, frame.header.link_index)
            now_m = time.monotonic()
            if isinstance(semantic, BMCUStatus) or not _STRICT_STATE:
                self.current_state[key] = semantic
                self.current_state_seen[key] = now_m
            elif isinstance(semantic, BMCUFullStatusRecord) and _FULL_STATUS_STATE:
                self._absorb_full_status(key, semantic, now_m)
            if isinstance(semantic, BMCUEvent):
                self.last_event[key] = semantic
                self.last_event_seen[key] = now_m
                _log_motion_fault(device_id, frame.header.link_index, semantic)
            elif isinstance(semantic, BMCUHello):
                self.last_hello[key] = semantic
                self.bmcu_hello_epoch[device_id] = self.bmcu_hello_epoch.get(device_id, 0) + 1

    async def persist_control_result(self, device_id: str, boot_id: int, result: ControlResult) -> None:
        boot_key, command_key, now = u64_hex(boot_id), u64_decimal(result.command_sequence), _utcnow()
        async with self._session_factory() as db:
            existing = (
                await db.execute(
                    select(BMCUBinaryControlResult.id).where(
                        BMCUBinaryControlResult.device_id == device_id,
                        BMCUBinaryControlResult.pico_boot_id == boot_key,
                        BMCUBinaryControlResult.command_sequence == command_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                db.add(
                    BMCUBinaryControlResult(
                        device_id=device_id,
                        pico_boot_id=boot_key,
                        command_sequence=command_key,
                        result=result.result,
                        detail=result.detail,
                        recorded_at=now,
                    )
                )
                await db.commit()

    def _absorb_full_status(self, key, record, now_m) -> None:
        """Rebuild the realtime view from the periodic full snapshot.

        A bridge can stop emitting STATUS entirely while its full snapshot keeps
        arriving — observed here across 45 consecutive boot sessions — and the
        loader view then ages indefinitely with no way to refresh it. GLOBAL
        carries every STATUS field; COUNTERS arrives later in the same snapshot
        and completes it.
        """
        if record.record_type == FULL_STATUS_COUNTERS:
            # Counters are cumulative, so the newest known set is carried
            # forward into snapshots that have not delivered theirs yet.
            self.full_status_counters[key] = record.record_data
            pending = self.full_status_global.get(key)
            # Only complete the snapshot this record belongs to: re-dating an
            # older GLOBAL would present a stale loader view as current.
            if pending is None or pending.snapshot_id != record.snapshot_id:
                return
            record = pending
        elif record.record_type == FULL_STATUS_GLOBAL:
            self.full_status_global[key] = record
        else:
            return
        status = status_from_full_status(record, self.full_status_counters.get(key))
        if status is not None:
            self.current_state[key] = status
            self.current_state_seen[key] = now_m

    async def _newest_semantic(self, db, device_id: str, link_index: int, kind: int, accept=None, boot_id=None):
        """Newest decodable semantic of one BMCU kind for one link.

        Queried per link rather than with a single global scan: STATUS rates
        differ wildly between links, so a shared row budget lets a busy link
        starve a quiet one out of ever being restored.
        """
        conditions = [
            text(REHYDRATE_KINDS_SQL),
            BMCUBinaryRecord.message_type == MessageType.BMCU_FRAME,
            BMCUBinaryRecord.raw_bmcu_frame.isnot(None),
            BMCUBinaryRecord.bmcu_kind == kind,
            BMCUBinaryRecord.device_id == device_id,
            BMCUBinaryRecord.link_index == link_index,
        ]
        if boot_id is not None:
            conditions.append(BMCUBinaryRecord.pico_boot_id == boot_id)
        rows = (
            await db.execute(
                select(BMCUBinaryRecord)
                .where(*conditions)
                .order_by(BMCUBinaryRecord.server_received_at.desc())
                .limit(_REHYDRATE_SCAN_LIMIT)
            )
        ).scalars()
        for row in rows:
            try:
                semantic = decode_semantic(decode_wire_frame(row.raw_bmcu_frame))
            except InvalidBMCUFrame:
                continue
            if semantic is not None and (accept is None or accept(semantic)):
                return semantic, row.server_received_at
        return None, None

    async def _restorable_links(self, db) -> list[tuple[str, int]]:
        """Every (device, link) with a stored HELLO, STATUS or FULL_STATUS frame.

        Two index seeks per link: a GROUP BY would read every row of the index,
        and so does SQLite for ``(device_id, link_index) > (?, ?)``, which it
        seeks by the first column only.
        """
        first = (
            select(BMCUBinaryRecord.device_id, BMCUBinaryRecord.link_index)
            .where(text(REHYDRATE_KINDS_SQL))
            .order_by(BMCUBinaryRecord.device_id, BMCUBinaryRecord.link_index)
            .limit(1)
        )
        links: list[tuple[str, int]] = []
        row = (await db.execute(first)).first()
        while row is not None:
            device_id, link_index = row
            links.append((device_id, link_index))
            row = (
                await db.execute(
                    first.where(BMCUBinaryRecord.device_id == device_id, BMCUBinaryRecord.link_index > link_index)
                )
            ).first() or (await db.execute(first.where(BMCUBinaryRecord.device_id > device_id))).first()
        return links

    async def rehydrate_current_state(self) -> None:
        """Restore latest decoded per-link state before accepting Pico sessions."""
        async with self._session_factory() as db:
            self.rehydrated_boot_ids = dict(
                (await db.execute(select(BMCUBinaryDevice.device_id, BMCUBinaryDevice.pico_boot_id))).all()
            )
            links = await self._restorable_links(db)
            now_m, now = time.monotonic(), _utcnow()
            for device_id, link_index in links:
                key = (device_id, link_index)
                status, received_at = await self._newest_semantic(db, device_id, link_index, 2)
                if _FULL_STATUS_STATE:
                    # A bridge that emits no STATUS still snapshots, and that
                    # snapshot is usually far newer than the last STATUS frame.
                    record, snapshot_at = await self._newest_semantic(
                        db, device_id, link_index, 115, lambda item: item.record_type == FULL_STATUS_GLOBAL
                    )
                    if record is not None and (received_at is None or snapshot_at > received_at):
                        counters, _ = await self._newest_semantic(
                            db, device_id, link_index, 115, lambda item: item.record_type == FULL_STATUS_COUNTERS
                        )
                        rebuilt = status_from_full_status(
                            record, counters.record_data if counters is not None else None
                        )
                        if rebuilt is not None:
                            status, received_at = rebuilt, snapshot_at
                if isinstance(status, BMCUStatus):
                    self.current_state[key] = status
                    # Age the restored snapshot by how old the record actually
                    # is, so a restart cannot present hours-old values as fresh.
                    age_s = 0.0
                    if received_at is not None:
                        # server_received_at is stored naive-UTC, like _utcnow().
                        stamped = received_at.replace(tzinfo=None) if received_at.tzinfo else received_at
                        age_s = max(0.0, (now - stamped).total_seconds())
                    self.current_state_seen[key] = now_m - age_s
                boot_id = self.rehydrated_boot_ids.get(device_id)
                hello, _ = await self._newest_semantic(db, device_id, link_index, 1, boot_id=boot_id)
                if isinstance(hello, BMCUHello):
                    self.last_hello[key] = hello
            # No BMCU boot id exists on the wire, so the HELLO count stands in
            # for a boot session. Seed it from history to stay monotonic across
            # bambuddy restarts. Counted per link to stay an index seek.
            epochs: dict[str, int] = {}
            for device_id, link_index in links:
                count = (
                    await db.execute(
                        select(func.count()).where(
                            text(REHYDRATE_KINDS_SQL),
                            BMCUBinaryRecord.device_id == device_id,
                            BMCUBinaryRecord.link_index == link_index,
                            BMCUBinaryRecord.bmcu_kind == 1,
                            BMCUBinaryRecord.message_type == MessageType.BMCU_FRAME,
                        )
                    )
                ).scalar_one()
                if count:
                    epochs[device_id] = epochs.get(device_id, 0) + count
            self.bmcu_hello_epoch.update(epochs)
