"""Read-only health probes against fake kernel files and a simulated service journal."""
import json
import subprocess
from unittest.mock import Mock

import pytest

from tftpush import web_health as health

INVOCATION = "c" * 32
UNIT = f"ActiveState=active\nInvocationID={INVOCATION}\nNRestarts=1\n"


def journal(*messages):
    return "\n".join(json.dumps({"MESSAGE": "2026-12-01 12:00:00,123 tftpush." + msg}) for msg in messages)


@pytest.fixture
def pi(tmp_path, monkeypatch):
    monkeypatch.setattr(health, "HWMON", tmp_path / "hwmon")
    monkeypatch.setattr(health.thermal, "POWER_SAMPLE", tmp_path / "run" / "power")
    monkeypatch.setattr(health, "BUILD", tmp_path / "BUILD")
    monkeypatch.setattr(health, "USB", tmp_path / "usb")
    monkeypatch.setattr(health.thermal, "THROTTLED_PATH", tmp_path / "voltage")
    monkeypatch.setattr(health.thermal, "read_temp", lambda: 48.5)
    monkeypatch.setattr(health.daynight, "clock_synced", lambda: True)
    health.BUILD.write_text("source  v2.0.0-14-gabc1234\nbase  private\n")
    device = health.USB / "1-1"
    device.mkdir(parents=True)
    (device / "idVendor").write_text("1314\n")
    (device / "idProduct").write_text("1521\n")
    return device


def test_connected_snapshot_never_exports_identifiers_or_raw_logs(pi):
    logs = journal("auto INFO stage: connecting", "carlinkit INFO dongle: waiting",
                   "carlinkit INFO phone connected to the dongle: private",
                   "carlinkit INFO dongle: connected", "auto INFO stage: streaming",
                   "auto WARNING PIN 123456", "auto INFO Private SSID")
    run = Mock(side_effect=[UNIT, logs, "b true\nb false\nb true\n", "", ""])
    d = health.snapshot(run)
    assert d["phone"] == "Connected" and d["tft"] == "Streaming" and d["dongle"] is True
    assert d["service"] == "Running" and d["restarts"] == 1 and d["bluetooth"] == "Powered on"
    assert d["build"] == "abc1234" and d["temperature"] == 48.5 and d["synced"]
    assert d["uptime"] >= 0 and d["power"] is None
    assert not any(x in json.dumps(d).lower() for x in ["private", "123456", INVOCATION, "ssid"])
    unit, log, bt, kernel, disk = run.call_args_list
    assert unit.args[:3] == ("systemctl", "show", "tftpush.service")
    assert "_SYSTEMD_INVOCATION_ID=" + INVOCATION in log.args and "-b" in log.args
    assert kernel.args[:3] == ("journalctl", "-k", "-b")
    assert disk.args[:3] == ("journalctl", "-k", "-b")
    assert bt.args[:3] == ("busctl", "--auto-start=no", "get-property")
    assert all(call.kwargs["timeout"] <= 2 for call in run.call_args_list)


@pytest.mark.parametrize("status", ["inactive", "failed", "activating", "invalid"])
def test_stopped_or_unknown_service_cannot_reuse_a_previous_connection(pi, status):
    run = Mock(side_effect=[UNIT.replace("=active", "=" + status), "b false\nb false\nb true", "", ""])
    d = health.snapshot(run)
    assert d["phone"] is d["tft"] is None
    assert d["bluetooth"] == "Off" and d["service"] != "Running"
    journals = [call.args[:3] for call in run.call_args_list if call.args[0] == "journalctl"]
    assert journals == [("journalctl", "-k", "-b")] * 2  # no stale service history


def test_unplug_and_failed_session_replace_earlier_states(pi):
    logs = journal("auto INFO stage: streaming", "carlinkit INFO dongle: connected",
                   "auto WARNING session failed: unavailable", "carlinkit INFO dongle: waiting")
    assert health.links(Mock(return_value=logs), INVOCATION) == ("Waiting", "Disconnected")
    (pi / "idProduct").write_text("0000")
    run = Mock(side_effect=[UNIT, journal("carlinkit INFO dongle: connected"), "b true\nb true\nb true", "", ""])
    d = health.snapshot(run)
    assert d["dongle"] is False and d["phone"] == "No dongle"
    assert d["bluetooth"] == "Ready to pair"


@pytest.mark.parametrize("bits,expected", [("0x0", "Normal"), ("0x10000", "Low earlier"),
                                           ("0x10001", "Low voltage"), ("invalid", None)])
def test_power_status_distinguishes_history(pi, bits, expected):
    health.thermal.THROTTLED_PATH.write_text(bits)
    assert health.snapshot(Mock(return_value=""))["power"] == expected


def test_unavailable_readings_are_not_reported_as_healthy(pi, monkeypatch):
    (pi / "idVendor").unlink()
    health.BUILD.write_text("source  invalid-private-name")
    monkeypatch.setattr(health.thermal, "read_temp", lambda: None)
    monkeypatch.setattr(health.daynight, "clock_synced", lambda: False)
    run = Mock(side_effect=[OSError(), subprocess.TimeoutExpired("busctl", 1), OSError(), OSError()])
    d = health.snapshot(run)
    assert all(d[k] is None for k in ("dongle", "service", "phone", "bluetooth", "temperature",
                                     "power", "build", "restarts", "tft"))
    assert not d["synced"]


def test_invalid_invocation_never_reads_other_journal_entries():
    run = Mock(return_value='bad\n{}\n{"MESSAGE":[1]}')
    assert health.links(run, "not-an-id") == (None, None)
    run.assert_not_called()
    assert health.links(run, INVOCATION) == (None, None)


@pytest.mark.parametrize("bits,alarm,expected", [
    (0, "1", "Low voltage"), (1, "0", "Low earlier"), (0x10000, "0", "Low earlier"),
    (None, "0", "Normal"), (None, "bad", None), (1, None, "Low voltage"),
    (0, None, "Normal"), (0x10000, None, "Low earlier"),
])
def test_power_without_legacy_sysfs(pi, bits, alarm, expected):
    health.thermal.publish_power(bits)
    for index, name in enumerate(["unrelated", "rpi_volt"]):
        folder = health.HWMON / f"hwmon{index}"
        folder.mkdir(parents=True)
        (folder / "name").write_text(name + "\n")
        if index == 0 or alarm is not None:
            (folder / "in0_lcrit_alarm").write_text("1" if index == 0 else alarm)
    assert health.power_status(Mock(return_value="")) == expected


@pytest.mark.parametrize("message,expected", [
    ("hwmon hwmon1: Undervoltage detected!\n", "Low earlier"),
    ("Under-voltage detected! (0x00050005)", "Low earlier"),
    ("unrelated: Undervoltage detected!", "Normal"),
    ("hwmon hwmon1: Voltage normalised", "Normal"),
])
def test_current_boot_history_after_flags_cleared(pi, message, expected):
    health.thermal.publish_power(0)
    run = Mock(return_value=message)
    assert health.power_status(run) == expected
    assert run.call_args.args[:7] == ("journalctl", "-k", "-b", "--no-pager", "-n", "1", "-o")


def test_missing_sensors_and_no_journal_are_unknown(pi):
    assert health.power_status(Mock(side_effect=subprocess.TimeoutExpired("journalctl", 1))) is None
    assert health.power_status(Mock(return_value="Under-voltage detected!")) == "Low earlier"


def test_partition_space_and_superblock_flags(tmp_path, monkeypatch):
    mounts = tmp_path / "mountinfo"
    monkeypatch.setattr(health, "MOUNTINFO", mounts)
    mounts.write_text("1 2 1:2 / / ro,relatime - ext4 /dev/root rw,errors=remount-ro\n"
                      "2 1 1:1 / /boot/firmware ro - vfat /dev/mmcblk0p1 ro\n")
    stats = Mock(side_effect=[Mock(f_bavail=11, f_blocks=100, f_frsize=4096),
                              Mock(f_bavail=0, f_blocks=200, f_frsize=512)])
    monkeypatch.setattr(health.os, "statvfs", stats)
    run = Mock(return_value="EXT4-fs error (device mmcblk0p2): private detail")
    assert health.storage(run) == {
        "system": dict(free=45056, total=409600, readOnly=False),
        "boot": dict(free=0, total=102400, readOnly=True), "warning": True}
    assert run.call_args.args[:3] == ("journalctl", "-k", "-b")


def test_missing_storage_data_and_kernel_warnings(tmp_path, monkeypatch):
    mounts = tmp_path / "mountinfo"
    monkeypatch.setattr(health, "MOUNTINFO", mounts)
    assert health.storage(Mock(side_effect=OSError())) == {"warning": False}
    mounts.write_text("invalid\n1 2 1:2 / / ro,relatime - ext4 /dev/root rw\n")
    monkeypatch.setattr(health.os, "statvfs", Mock(side_effect=OSError()))
    for line in ("FAT-fs (mmcblk0p1): Volume was not properly unmounted. Some data may be corrupt.",
                 "Buffer I/O error on dev mmcblk0p2", "mmc0: Timeout waiting for interrupt"):
        assert health.storage(Mock(return_value=line)) == {"warning": True}
