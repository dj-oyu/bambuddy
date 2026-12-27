"""A restart must not read the whole BMCU telemetry table.

rehydrate_current_state() runs before port 8000 opens. Without an index for it
every query read all of bmcu_binary_records, so startup time grew with the
table: 6 minutes at 3.2 GB.
"""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.core import database as database_module, db_dialect
from backend.app.core.database import Base, load_all_models, run_migrations
from backend.app.models.bmcu_binary import BMCUBinaryDevice, BMCUBinaryRecord
from backend.app.services.bmcu_binary import persistence as persistence_module
from backend.app.services.bmcu_binary.bmcu_decoder import BMCUStatus, validate_alpha3_wire_frame
from backend.app.services.bmcu_binary.constants import MessageType
from backend.app.services.bmcu_binary.messages import decode_bmcu_frame
from backend.app.services.bmcu_binary.persistence import BinaryPersistence
from backend.app.services.bmcu_binary.storage_keys import u64_decimal
from backend.tests.unit.test_bmcu_binary_persistence import _bmcu_hello_frame, _frame

pytestmark = pytest.mark.sqlite_only

INDEX = "ix_bmcu_binary_rehydrate"
START = datetime(2026, 12, 1)


@pytest.fixture(autouse=True)
def force_sqlite_dialect(monkeypatch):
    monkeypatch.setattr(db_dialect, "is_sqlite", lambda: True)
    monkeypatch.setattr(db_dialect, "is_postgres", lambda: False)
    monkeypatch.setattr(database_module, "is_sqlite", lambda: True)


def _row(device, link, sequence, frame, kind, boot="b1"):
    return BMCUBinaryRecord(
        device_id=device,
        pico_boot_id=boot,
        transport_sequence=u64_decimal(sequence),
        link_index=link,
        flags=0,
        message_type=MessageType.BMCU_FRAME,
        received_at_us=u64_decimal(sequence),
        server_received_at=START + timedelta(seconds=sequence),
        bmcu_kind=kind,
        raw_payload=frame.payload,
        raw_bmcu_frame=decode_bmcu_frame(frame.payload, validate_alpha3_wire_frame).wire_bytes,
    )


@pytest.fixture
async def old_database(tmp_path):
    """Two devices, three links, mostly EVENT frames, from before the index."""
    load_all_models()
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'old.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text(f"DROP INDEX {INDEX}"))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    status, counters = _frame("bmcu_status.bin", 1), _frame("bmcu_full_status_counters.bin", 1)
    snapshot, happening = _frame("bmcu_full_status_global.bin", 1), _frame("bmcu_event.bin", 1)
    hello = _bmcu_hello_frame(1, 1)
    async with factory() as db:
        for device in ("a", "b"):
            db.add(
                BMCUBinaryDevice(
                    device_id=device,
                    firmware="1",
                    pico_boot_id="b1",
                    first_seen_at=START,
                    last_seen_at=START,
                    oldest_available_sequence=u64_decimal(0),
                    newest_available_sequence=u64_decimal(0),
                )
            )
        db.add_all(
            [
                _row("a", 0, 1, hello, 1, boot="b0"),
                _row("a", 0, 2, hello, 1),
                _row("a", 0, 3, status, 2),
                _row("a", 1, 4, hello, 1),
                _row("a", 1, 5, status, 2),
                _row("a", 1, 6, snapshot, 115),
                _row("a", 1, 7, counters, 115),
                _row("b", 0, 8, status, 2),
                # Only events: nothing to restore for this link.
                _row("b", 3, 9, happening, 3),
            ]
        )
        db.add_all([_row("a", n % 2, n, happening, 3) for n in range(100, 400)])
        await db.commit()
    yield engine, factory
    await engine.dispose()


async def _index_root(engine):
    async with engine.connect() as conn:
        return (
            await conn.execute(text("SELECT rootpage, sql FROM sqlite_master WHERE name = :n"), {"n": INDEX})
        ).first()


async def _rehydrate(factory):
    restored = BinaryPersistence(factory)
    await restored.rehydrate_current_state()
    return restored


@pytest.mark.asyncio
async def test_upgrade_builds_the_index_once_and_as_the_model_declares_it(old_database, tmp_path) -> None:
    engine, _factory = old_database
    assert await _index_root(engine) is None
    async with engine.begin() as conn:
        await run_migrations(conn)
    built = await _index_root(engine)
    assert built is not None
    async with engine.begin() as conn:
        await run_migrations(conn)
    assert await _index_root(engine) == built

    fresh = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fresh.db'}")
    async with fresh.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    declared = await _index_root(fresh)
    await fresh.dispose()
    assert " ".join(built.sql.replace("IF NOT EXISTS ", "").split()) == " ".join(declared.sql.split())


@pytest.mark.asyncio
async def test_failed_upgrade_leaves_the_old_database_usable(old_database) -> None:
    engine, factory = old_database
    with pytest.raises(RuntimeError, match="power cut"):
        async with engine.begin() as conn:
            await run_migrations(conn)
            raise RuntimeError("power cut")
    assert await _index_root(engine) is None
    assert len((await _rehydrate(factory)).current_state) == 3


@pytest.mark.asyncio
async def test_rehydrate_restores_every_link_from_an_upgraded_database(old_database) -> None:
    engine, factory = old_database
    async with engine.begin() as conn:
        await run_migrations(conn)
    restored = await _rehydrate(factory)
    assert set(restored.current_state) == {("a", 0), ("a", 1), ("b", 0)}
    assert all(isinstance(state, BMCUStatus) for state in restored.current_state.values())
    assert restored.current_state[("a", 0)].pull_pct == (19, 20, 21, 22)
    # The snapshot is newer than the last STATUS, and its counters complete it.
    assert restored.current_state[("a", 1)].pull_pct == (59, 46, 56, 53)
    assert restored.current_state[("a", 1)].crc_error == 197
    assert set(restored.last_hello) == {("a", 0), ("a", 1)}
    assert restored.bmcu_hello_epoch == {"a": 3}


@pytest.mark.asyncio
async def test_rehydrate_never_scans_the_telemetry_table(old_database) -> None:
    engine, factory = old_database
    async with engine.begin() as conn:
        await run_migrations(conn)
    statements = []

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _collect(_conn, _cursor, statement, parameters, _context, _many):
        if "bmcu_binary_records" in statement:
            statements.append((statement, parameters))

    await _rehydrate(factory)
    event.remove(engine.sync_engine, "before_cursor_execute", _collect)
    assert len(statements) > 10
    async with engine.connect() as conn:
        for statement, parameters in statements:
            plan = [row[3] for row in await conn.exec_driver_sql(f"EXPLAIN QUERY PLAN {statement}", parameters)]
            reads = [step for step in plan if "bmcu_binary_records" in step]
            assert reads and all(INDEX in step for step in reads), plan
            # No sort either: the newest rows must come straight off the index.
            assert not any("TEMP B-TREE" in step for step in plan), plan


@pytest.mark.asyncio
async def test_rehydrate_does_no_more_work_as_telemetry_piles_up(old_database, monkeypatch) -> None:
    monkeypatch.setattr(persistence_module, "_REHYDRATE_SCAN_LIMIT", 20)
    engine, factory = old_database
    async with engine.begin() as conn:
        await run_migrations(conn)

    async def steps():
        """SQLite's own work counter: one tick per 10 virtual machine steps."""
        ticks = 0

        def tick():
            nonlocal ticks
            ticks += 1

        @event.listens_for(engine.sync_engine, "checkout")
        def _count(dbapi_connection, _record, _proxy):
            dbapi_connection.driver_connection._conn.set_progress_handler(tick, 10)

        await _rehydrate(factory)
        event.remove(engine.sync_engine, "checkout", _count)
        return ticks

    async def pile_up(start, count):
        kinds = [
            (3, _frame("bmcu_event.bin", 1)),
            (2, _frame("bmcu_status.bin", 1)),
            (115, _frame("bmcu_full_status_global.bin", 1)),
        ]
        async with factory() as db:
            for n in range(start, start + count):
                kind, frame = kinds[n % 3]
                db.add(_row("a", n // 3 % 2, n, frame, kind))
            await db.commit()

    # Past the newest rows a query may read, more rows must cost nothing.
    await pile_up(1000, 300)
    before = await steps()
    await pile_up(2000, 1500)
    assert await steps() <= before * 1.1
