"""A1 mini pre-print swap. Reconstruct the two AMS notices and 32-bit print_error."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from backend.app import main
from backend.app.services.bambu_mqtt import BambuMQTTClient
from backend.app.services.hms_retry import ESCALATE, RECOVERED, HmsRetryTracker

MISMATCHES = [{"attr": 0x05010400, "code": 0x10044}, {"attr": 0x05000400, "code": 0x10044}]
CUTTER = "0300_800B"
REPORT = {"gcode_state": "PAUSE", "print_error": 0x0300800B, "subtask_id": "12345", "hms": MISMATCHES}


@pytest.fixture
def client(monkeypatch, tmp_path):
    c = BambuMQTTClient(ip_address="192.0.2.1", serial_number="TESTCUT", access_code="test")
    c.state.connected = True
    c._client = MagicMock()
    c._client.publish.return_value.rc = 0
    c._update_state(REPORT.copy())
    monkeypatch.setattr(main.app_settings, "base_dir", tmp_path)
    monkeypatch.setattr(main, "_HMS_AUTO_CLEAR_CODES", {CUTTER, "0500_409D"})
    monkeypatch.setattr(main, "_CUTTER_CLEAR_ENABLED", True)
    monkeypatch.setattr(main, "_CUTTER_AUTO_RESUME", False)
    main._cutter_auto_resume_state.clear()
    monkeypatch.setenv("BAMBUDDY_HMS_BMCU_MISMATCH_COMPANIONS", "1")
    monkeypatch.setattr(main.printer_manager, "get_client", lambda _pid: c)
    return c


async def observe(client):
    status = client.state
    present, blockers = main._hms_status_inputs(status)
    hold = await main._guard_cutter_pause(1, status, present)
    return HmsRetryTracker().tick(
        1,
        now=10,
        connected=status.connected,
        print_active=False,
        autoclear_present=present,
        other_serious=blockers,
        hold_reason=hold,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("notices", [[], MISMATCHES[:1], MISMATCHES[1:], MISMATCHES])
async def test_clear_once_keeps_firmware_reports_and_blocks_retry(client, notices):
    client._update_state({"hms": notices})
    errors = list(client.state.hms_errors)
    actions = await observe(client)
    assert [a.kind for a in actions] == [ESCALATE]
    assert "clear requested" in actions[0].blocked_reason
    assert client.state.hms_errors == errors
    client._update_state(REPORT.copy())
    await observe(client)
    client._client.publish.assert_called_once()
    assert json.loads(client._client.publish.call_args.args[1])["print"]["command"] == "clean_print_error"


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["reject", "exception"])
async def test_ambiguous_send_is_never_replayed(client, failure):
    if failure == "reject":
        client._client.publish.return_value.rc = 1
    else:
        client._client.publish.side_effect = OSError
    assert "send failed" in (await observe(client))[0].blocked_reason
    await observe(client)
    client._client.publish.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,value",
    [
        ("state", "RUNNING"),
        ("connected", False),
        ("subtask_id", None),
        ("subtask_id", "0"),
        ("subtask_id", "23456"),
        ("cutter_report_at", 0),
        ("cutter_report_at", -100),
    ],
)
async def test_unknown_stale_or_changed_state(client, field, value):
    setattr(client.state, field, value)
    await observe(client)
    client._client.publish.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "extra",
    [
        {"attr": 0x05020400, "code": 0x10044},
        {"attr": 0x05000401, "code": 0x10044},
        {"attr": 0x07004500, "code": 0x20001},
        {"attr": 0x05000000, "code": 0x1409D},
        {"attr": 0x07002100, "code": 0x20006},
    ],
)
async def test_any_unexpected_companion_blocks_even_allowlisted_or_ignored(client, extra):
    client._update_state({"hms": [*MISMATCHES, extra]})
    await observe(client)
    client._client.publish.assert_not_called()


@pytest.mark.asyncio
async def test_disable_switches_and_allowlist(client, monkeypatch):
    monkeypatch.setenv("BAMBUDDY_HMS_BMCU_MISMATCH_COMPANIONS", "0")
    await observe(client)
    client._update_state({"hms": []})
    monkeypatch.setattr(main, "_CUTTER_CLEAR_ENABLED", False)
    await observe(client)
    monkeypatch.setattr(main, "_CUTTER_CLEAR_ENABLED", True)
    monkeypatch.setattr(main, "_CUTTER_AUTO_RESUME", False)
    main._cutter_auto_resume_state.clear()
    monkeypatch.setattr(main, "_HMS_AUTO_CLEAR_CODES", set())
    await observe(client)
    client._client.publish.assert_not_called()


@pytest.mark.asyncio
async def test_telemetry_disappears_during_reservation(client, monkeypatch):
    def changed(*args):
        client._update_state({"print_error": 0})
        return True

    monkeypatch.setattr(main, "_reserve_cutter_clear", changed)
    await observe(client)
    client._client.publish.assert_not_called()


def test_zero_after_pause_is_not_return_confirmation(client):
    for update in ({}, {"print_error": 0, "hms": []}, {"gcode_state": "PAUSE"}):
        client._update_state(update)
        assert main._cutter_guarded(client.state)
        assert not main._attempt_hms_auto_clear(1, CUTTER)
        assert not main._attempt_hms_auto_clear(1, "0500_409D")
        assert not main._execute_hms_continue(1, SimpleNamespace(short_code="0700_8001"))
    client._client.publish.assert_not_called()
    client._update_state({"gcode_state": "RUNNING"})
    assert not main._cutter_guarded(client.state)


@pytest.mark.asyncio
async def test_pause_alert_stays_open_until_the_printer_reports_running(client, monkeypatch):
    monkeypatch.setattr(main, "_CUTTER_CLEAR_ENABLED", False)
    tracker = HmsRetryTracker(absent_grace_s=1)

    async def tick(now):
        status = client.state
        present, blockers = main._hms_status_inputs(status)
        hold = await main._guard_cutter_pause(1, status, present)
        return tracker.tick(
            1,
            now=now,
            connected=status.connected,
            print_active=True,
            autoclear_present=present,
            other_serious=blockers,
            hold_reason=hold,
        )

    client._update_state({"print_error": 0, "hms": []})
    assert [action.kind for action in await tick(1)] == [ESCALATE]
    tracker.mark_notified(1, CUTTER)
    assert not await tick(10)

    client._update_state({"gcode_state": "RUNNING", "total_layer_num": 10})
    assert [action.kind for action in await tick(11)] == [RECOVERED]
    client._client.publish.assert_not_called()


def test_cutter_pause_log_includes_firmware_stage_once(client, caplog):
    client._update_state({"gcode_state": "RUNNING", "print_error": 0})
    report = dict(REPORT, stg_cur=4, layer_num=0, mc_percent=0)
    client._update_state(report)
    client._update_state(report)

    entries = [record.message for record in caplog.records if "Printer reported cutter pause" in record.message]
    assert len(entries) == 1
    assert "job=12345, previous_state=RUNNING, stage=4, layer=0, progress=0" in entries[0]


@pytest.mark.asyncio
async def test_next_job_has_own_budget(client):
    await observe(client)
    client._update_state({"gcode_state": "FINISH", "print_error": 0})
    client._update_state(dict(REPORT, subtask_id="23456"))
    await observe(client)
    assert client._client.publish.call_count == 2


@pytest.mark.asyncio
async def test_reconnect_needs_a_fresh_report(client, monkeypatch):
    for name in ("_request_push_all", "_request_version", "_prime_kprofile_request"):
        monkeypatch.setattr(client, name, MagicMock())
    client._client.subscribe.return_value = (0, 1)
    client._on_connect(client._client, None, None, 0)
    client._update_state({"hms": MISMATCHES})
    await observe(client)
    client._client.publish.assert_not_called()
    client._update_state({"print_error": 0x0300800B})
    await observe(client)
    client._client.publish.assert_called_once()


@pytest.mark.asyncio
async def test_restart_with_existing_reservation(client, tmp_path):
    directory = tmp_path / "cutter-clears"
    directory.mkdir()
    (directory / "1-12345").touch()
    await observe(client)
    client._client.publish.assert_not_called()


@pytest.mark.asyncio
async def test_unwritable_reservation_blocks_publish(client, tmp_path):
    (tmp_path / "cutter-clears").touch()
    await observe(client)
    client._client.publish.assert_not_called()


@pytest.mark.asyncio
async def test_cutter_auto_resume_clears_and_resumes(client, monkeypatch):
    monkeypatch.setattr(main, "_CUTTER_AUTO_RESUME", True)
    monkeypatch.setattr(main, "_CUTTER_AUTO_RESUME_DELAY_S", 0)
    monkeypatch.setattr(main, "_CUTTER_AUTO_RESUME_COOLDOWN_S", 0)
    client._update_state({"hms": MISMATCHES})
    hold = await main._guard_cutter_pause(1, client.state, {CUTTER: 2})
    assert "auto-resume sent" in hold
    cmds = [json.loads(c.args[1])["print"]["command"] for c in client._client.publish.call_args_list]
    assert cmds == ["clean_print_error", "resume"]


@pytest.mark.asyncio
async def test_cutter_auto_resume_cap_and_other_error_block(client, monkeypatch):
    monkeypatch.setattr(main, "_CUTTER_AUTO_RESUME", True)
    monkeypatch.setattr(main, "_CUTTER_AUTO_RESUME_DELAY_S", 0)
    monkeypatch.setattr(main, "_CUTTER_AUTO_RESUME_COOLDOWN_S", 0)
    monkeypatch.setattr(main, "_CUTTER_AUTO_RESUME_MAX", 1)
    client._update_state({"hms": MISMATCHES})
    await main._guard_cutter_pause(1, client.state, {CUTTER: 2})
    hold = await main._guard_cutter_pause(1, client.state, {CUTTER: 2})
    assert "limit reached" in hold
    # A different real error blocks auto-resume entirely.
    main._cutter_auto_resume_state.clear()
    client._update_state({"hms": [{"attr": 0x07004500, "code": 0x20001}]})
    assert main._cutter_auto_resume_eligible(client.state) is None
