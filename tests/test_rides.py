"""Read-only projection of journal records into safe ride events."""
import json
import subprocess
from unittest.mock import Mock

import pytest

from tftpush import rides

BOOT = "e" * 32
OLD = "d" * 32


def log(second, text, boot=BOOT, kernel=False, clock=1770000000):
    return json.dumps(dict(_BOOT_ID=boot, _TRANSPORT="kernel" if kernel else "stdout",
                           __MONOTONIC_TIMESTAMP=str(second * 1_000_000),
                           __REALTIME_TIMESTAMP=str((clock + second) * 1_000_000),
                           MESSAGE=text if kernel else "2026-01-10 14:01:32,000 tftpush." + text))


def test_ride_summary_uses_boot_time_and_never_exports_raw_text():
    raw = [log(90, "carplay INFO CarPlay picture is moving again"),
           log(75, "carplay WARNING no new CarPlay picture for 60 s: showing the frozen card"),
           log(60, "session INFO first frame sent", clock=1800000000),
           log(55, "auto INFO stage: streaming"),
           log(40, "auto INFO stage: connecting"),
           log(30, "auto WARNING session failed: password=secret AA:BB:CC:DD:EE:FF"),
           log(20, "auto INFO stage: connecting"),
           log(12, "auto INFO Bluetooth name 'private'"),
           log(10, "auto INFO pairing code 123456"),
           log(20, "hwmon hwmon2: Undervoltage detected!", OLD, True),
           log(10, "carlinkit INFO dongle: connected", OLD)]
    current, earlier = rides.summarize(raw, BOOT)
    assert current["current"] and not earlier["current"]
    assert earlier["date"] == 1770000000
    assert current["first"] == 60 and current["attempts"] == 2 and current["warnings"] == 2
    assert current["total"] == 8 and earlier["total"] == 2 and earlier["warnings"] == 1
    assert [event["at"] for event in current["events"]] == [90, 75, 60, 55, 40, 30, 20, 12]
    assert earlier["events"][0]["label"] == "Low voltage detected"
    assert not any(k in json.dumps([current, earlier]) for k in [BOOT, OLD, "private", "secret", "123456", "AA:BB"])


@pytest.mark.parametrize("msg,warnings", [
    ("thermal WARNING thermal: now: under-voltage, throttled", 2),
    ("thermal WARNING thermal: Pi is hot: 81.0 C", 1),
    ("thermal WARNING thermal: Pi cooled down to 60.0 C", 0),
    ("carlinkit WARNING dongle link failed: private", 1),
    ("carlinkit INFO phone disconnected from the dongle", 0),
    ("auto WARNING Bluetooth startup: private", 1),
    ("auto INFO session ended; starting over", 0),
    ("session WARNING TFT shows our app but asks for no picture", 1),
])
def test_status_events(msg, warnings):
    result = rides.summarize([log(5, msg)], BOOT)
    assert result[0]["warnings"] == warnings


def test_ride_limits_and_missing_records():
    raw = [log(n, "auto WARNING session failed: private", f"{boot:032x}")
           for boot in range(15) for n in range(99, -1, -1)]
    data = rides.summarize(raw, BOOT)
    assert len(data) == 10 and all(len(r["events"]) == 60 for r in data)
    assert data[0]["events"][-1]["at"] == 40 and data[0]["warnings"] == 100
    assert rides.summarize(["", "null", "{", "{}", log(2, "unrelated"), log(-1, "auto INFO stage: wifi"),
                            log(3, "auto INFO stage: wifi", "bad"), log(1, "Under-voltage detected!")], BOOT) == []


def test_bounded_journal_request_and_failure(monkeypatch, tmp_path):
    boot = tmp_path / "boot"
    boot.write_text(BOOT)
    monkeypatch.setattr(rides, "BOOT", boot)
    run = Mock(return_value=log(12, "auto INFO stage: credentials"))
    assert rides.snapshot(run)[0]["current"]
    assert run.call_args.args[:4] == ("journalctl", "-r", "-n", "1500")
    assert run.call_args.kwargs == {"timeout": 2}
    assert "--follow" not in run.call_args.args and "-b" not in run.call_args.args
    run.side_effect = subprocess.TimeoutExpired("journalctl", 2)
    assert rides.snapshot(run) is None


@pytest.mark.parametrize("marker,phase", [
    ("auto INFO stage: connecting", "Bluetooth connection"),
    ("auto INFO stage: credentials", "Bluetooth credential exchange"),
    ("auto INFO stage: wifi", "bike Wi-Fi setup"),
    ("p2p INFO joined group on private", "TFT discovery on Wi-Fi"),
    ("auto INFO stage: streaming", "display connection"),
    ("session INFO mySPIN session ready (private)", "first picture request"),
    ("session INFO first frame sent", "picture streaming"),
])
def test_show_stage_of_failure_even_after_retry(marker, phase):
    ride = rides.summarize([
        log(40, "auto INFO stage: connecting"),
        log(30, "auto WARNING session failed: secret"),
        log(25, "carlinkit INFO dongle: waiting"),
        log(20, marker),
    ], BOOT)[0]
    assert ride["links"]["TFT"]["label"] == "Connecting to TFT"
    assert ride["last_warning"]["label"] == "TFT session failed during " + phase
    assert "private" not in str(ride) and "secret" not in str(ride)


def test_no_guessed_stage_after_restart_or_missing_history():
    def entry(text, invocation):
        return json.dumps(json.loads(log(24, text)) | {"_SYSTEMD_INVOCATION_ID": invocation})
    failed = entry("auto WARNING session failed: private", "two")
    for lines in [[failed], [failed, entry("auto INFO stage: wifi", "one")]]:
        ride = rides.summarize(lines, BOOT)[0]
        assert ride["last_warning"]["label"] == "TFT connection failed"


def test_usb_and_phone_are_independent_of_tft():
    messages = ["auto INFO stage: wifi", "carlinkit WARNING dongle link failed: private",
                "carlinkit INFO dongle: starting", "carlinkit INFO dongle: waiting",
                "carlinkit INFO dongle: connected", "carlinkit INFO phone disconnected from the dongle",
                "carlinkit INFO dongle: waiting"]
    ride = rides.summarize([log(i, msg) for i, msg in enumerate(messages)][::-1], BOOT)[0]
    assert ride["links"]["USB"]["label"] == "USB dongle waiting for phone"
    assert ride["links"]["iPhone"]["label"] == "Phone disconnected from dongle"
    assert ride["links"]["TFT"]["label"] == "Joining bike Wi-Fi"
    assert ride["last_warning"]["label"] == "USB dongle link failed"


def test_handlebar_events_are_received_keys_only_bounded_and_private():
    raw = [log(50, "carplay INFO key UP  PRESS -> CarPlay RIGHT"),
           log(48, "session INFO key LEFT  CLICK secret"), log(46, "session INFO key private"),
           log(45, "session INFO key WHEEL +  CLICK"), log(44, "session INFO key WHEEL -  PRESS"),
           log(43, "session INFO key RIGHT  LONG_PRESS"), log(42, "session INFO key OK  ABORT")]
    raw += [log(i, "session INFO key UP  RELEASE") for i in range(40, 0, -1)]
    raw += [log(1, "session INFO key BACK  CLICK", OLD)]
    current, earlier = rides.summarize(raw, BOOT)
    assert current["key_count"] == 44 and len(current["keys"]) == 24
    assert current["keys"][0] == {"at": 45, "key": "WHEEL+", "action": "CLICK"}
    assert current["keys"][2]["action"] == "LONG_PRESS"
    assert current["events"] == [] and earlier["key_count"] == 1
    assert "private" not in str(current) and "secret" not in str(current)


def test_phone_connection_failure_is_not_a_bike_wifi_failure():
    ride = rides.summarize([
        log(14, "carlinkit INFO dongle command CONNECT_DEVICE_FAILED"),
        log(13, "carlinkit INFO dongle command WIFI_DISCONNECTED"),
        log(12, "carlinkit INFO dongle command BT_CONNECTED"),
        log(11, "carlinkit INFO dongle command private"),
        log(10, "p2p INFO joined group on private"),
    ], BOOT)[0]
    assert ride["last_warning"]["label"] == "Phone connection failed at dongle"
    assert ride["links"]["TFT"]["label"] == "Bike Wi-Fi joined"
    assert ride["warnings"] == 1 and ride["total"] == 4
    assert "private" not in str(ride)


def test_boot_times_are_first_observations_even_after_clock_sync_and_retries():
    early = json.loads(log(18, "carplay INFO CarPlay: zoom private"))
    early["__MONOTONIC_TIMESTAMP"] = "18999876"
    rows = [log(n, "auto INFO stage: connecting") for n in range(200, 100, -1)]
    rows += [log(67, "session INFO first frame sent", clock=1800000000),
             log(42, "session INFO first frame sent"),
             log(40, "session INFO mySPIN session ready"),
             log(38, "p2p INFO joined group on private"),
             log(36, "carlinkit INFO dongle: connected"),
             log(32, "auto INFO stage: connecting"),
             log(28, "carlinkit INFO dongle: waiting"),
             log(22, "auto INFO Bluetooth name 'private'"),
             log(21, "bt INFO advertising private"),
             log(20, "carlinkit INFO dongle: starting"),
             json.dumps(early), log(24, "auto INFO Bluetooth name 'private'", OLD)]
    current, previous = rides.summarize(rows, BOOT)
    assert current["boot_ms"] == {
        "CarPlay service started": 18999, "USB dongle starting": 20000,
        "Bluetooth profile registered": 21000, "Bluetooth checks started": 22000,
        "USB dongle waiting for phone": 28000, "Connecting to TFT": 32000,
        "Phone connected to dongle": 36000, "Bike Wi-Fi joined": 38000,
        "TFT display ready": 40000, "First picture sent to TFT": 42000,
    }
    assert current["first"] == 42 and len(current["events"]) == 60
    assert previous["boot_ms"] == {"Bluetooth checks started": 24000}
    assert "private" not in str(current)


def test_missing_hardware_does_not_count_as_ready():
    rows = [log(21, "auto WARNING Bluetooth startup: failed"),
            log(20, "carlinkit INFO no Carlinkit dongle on USB")]
    assert rides.summarize(rows, BOOT)[0]["boot_ms"] == {}


def unit_log(second, unit, event=rides.STARTED, boot=BOOT, pid="1"):
    entry = json.loads(log(second, "unrecognised private text", boot))
    return json.dumps(dict(entry, _PID=pid, UNIT=unit, MESSAGE_ID=event))


def test_early_system_stages_are_boot_only_and_keep_first_launch():
    rows = [unit_log(100, "tftpush.service"),
            log(21, "auto WARNING session failed: private"),
            unit_log(20, "NetworkManager.service"),
            log(19, "auto INFO stage: connecting"),
            log(18, "carplay INFO CarPlay: zoom private"),
            unit_log(16, "tftpush.service"),
            unit_log(15, "tftpush-rtc.service"),
            unit_log(14, "bluetooth.service"),
            unit_log(13, "bluetooth.service", rides.STARTING),
            unit_log(12, "sysinit.target"),
            unit_log(11, "tftpush-rtc.service", rides.STARTING),
            unit_log(10, "local-fs.target"),
            unit_log(8, "tftpush-rtc.service", rides.STARTING, OLD)]
    current, previous = rides.summarize(rows, BOOT)
    assert current["boot_ms"] == {
        "Local filesystems mounted": 10000, "Clock check started": 11000,
        "System initialised": 12000, "BlueZ starting": 13000, "BlueZ ready": 14000,
        "Clock check finished": 15000, "TFT service launched": 16000,
        "CarPlay service started": 18000, "Connecting to TFT": 19000,
        "NetworkManager started": 20000,
    }
    assert previous["boot_ms"] == {"Clock check started": 8000}
    assert current["total"] == 3 and previous["total"] == 0
    assert current["links"]["TFT"]["label"] == "TFT session failed during Bluetooth connection"
    assert "private" not in json.dumps(current)


def test_system_events_require_pid_one_known_unit_and_valid_message_id():
    rows = [unit_log(1, "bluetooth.service", pid="12"),
            unit_log(2, "private.service"), unit_log(3, "tftpush.service", "failed"),
            unit_log(4, ["bluetooth.service"]), unit_log(5, "bluetooth.service", [])]
    assert rides.summarize(rows, BOOT) == []


def test_boot_stages_share_the_existing_bounded_journal_read(monkeypatch, tmp_path):
    boot = tmp_path / "boot"
    boot.write_text(BOOT)
    monkeypatch.setattr(rides, "BOOT", boot)
    run = Mock(return_value=unit_log(14, "bluetooth.service"))
    assert rides.snapshot(run)[0]["boot_ms"] == {"BlueZ ready": 14000}
    run.assert_called_once()
    args = run.call_args.args
    assert args[:4] == ("journalctl", "-r", "-n", "1500")
    assert "_PID=1" in args and "UNIT=tftpush-rtc.service" in args
    assert "MESSAGE_ID=" + rides.STARTING in args and "MESSAGE_ID=" + rides.STARTED in args
    assert args.count("+") == 2 and "_TRANSPORT=kernel" in args
