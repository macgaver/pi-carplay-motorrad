"""Read-only snapshots for the home dashboard. No device opens or radio discovery."""
import json
import os
from pathlib import Path
import re
import subprocess
import time

from . import __version__, daynight, thermal
from .carlinkit.protocol import USB_IDS

BUILD = Path("/opt/tftpush/BUILD")
HWMON = Path("/sys/class/hwmon")
USB = Path("/sys/bus/usb/devices")


def build_id():
    try:
        text = BUILD.read_text()
    except (OSError, UnicodeError):
        return None
    # Only the revision, never arbitrary contents of BUILD or a checkout path.
    match = re.search(r"^source\s+(?:v?[\d.]+-\d+-g)?([0-9a-f]{7,40}|v?\d+(?:\.\d+)+)(-dirty)?$",
                      text, re.MULTILINE)
    return match[1] + (match[2] or "") if match else None


def dongle_present():
    """The kernel already knows the USB IDs. Leave the dongle to the CarPlay process."""
    try:
        devices = list(USB.iterdir())
    except OSError:
        return None
    complete = True
    for device in devices:
        if ":" in device.name:  # USB interface, not a device
            continue
        try:
            ids = tuple(int((device / key).read_text(), 16) for key in ("idVendor", "idProduct"))
        except (OSError, ValueError):
            complete = False
            continue
        if ids in USB_IDS:
            return True
    return False if devices and complete else None


def probe(run, *args):
    try:
        return run(*args, timeout=1.5)
    except (OSError, subprocess.SubprocessError):
        return ""


def bluetooth(run):
    # Only read the onboard adapter's properties. Do not activate bluetoothd.
    flags = probe(run, "busctl", "--auto-start=no", "get-property", "org.bluez", "/org/bluez/hci0",
                  "org.bluez.Adapter1", "Powered", "Discoverable", "Pairable").splitlines()
    if len(flags) != 3 or not set(flags) <= {"b true", "b false"}:
        return None
    if flags[0] == "b false":
        return "Off"
    return "Ready to pair" if flags[1:] == ["b true", "b true"] else "Powered on"


def links(run, invocation):
    """Only report known state transitions from the current service instance."""
    phone = tft = None
    if not re.fullmatch(r"[0-9a-f]{32}", invocation):
        return phone, tft
    logs = probe(run, "journalctl", "-b", "--no-pager", "-n", "300", "-o", "json",
                 "--output-fields=MESSAGE", "_SYSTEMD_INVOCATION_ID=" + invocation)
    for line in logs.splitlines():
        try:
            msg = json.loads(line)["MESSAGE"]
        except (KeyError, TypeError, ValueError):
            continue
        if not isinstance(msg, str):
            continue
        if match := re.search(r"\btftpush\.carlinkit INFO dongle: (connected|waiting|absent|starting)$", msg):
            phone = {"connected": "Connected", "waiting": "Waiting",
                     "absent": "Disconnected", "starting": "Waiting"}[match[1]]
        elif match := re.search(r"\btftpush\.auto INFO stage: (connecting|credentials|wifi|streaming)$", msg):
            tft = {"connecting": "Connecting", "credentials": "Bluetooth", "wifi": "Joining Wi-Fi",
                   "streaming": "Streaming"}[match[1]]
        elif re.search(r"\btftpush\.auto (?:WARNING session failed:|INFO session ended;)", msg):
            tft = "Disconnected"
        elif tft is None and msg.endswith("tftpush.auto INFO visible to the bike for pairing"):
            tft = "Waiting"
    return phone, tft


def voltage_alarm():
    for sensor in HWMON.glob("hwmon*"):
        try:
            if (sensor / "name").read_text().strip() != "rpi_volt":
                continue
            alarm = (sensor / "in0_lcrit_alarm").read_text().strip()
        except (OSError, UnicodeError):
            continue
        if alarm in ("0", "1"):
            return alarm == "1"
    return None


def power_status(run):
    bits = thermal.sysfs_flags(thermal.THROTTLED_PATH)
    alarm = None
    if bits is None:
        bits = thermal.cached_power()
        alarm = voltage_alarm()
    if alarm is True or (alarm is None and bits is not None and bits & 1):
        return "Low voltage"
    if bits is not None and bits & 0x10001:
        return "Low earlier"
    # rpi_volt clears sticky flags between samples. Recover short dips from
    # this boot's kernel messages, without exposing raw journal text.
    pattern = r"^(?:hwmon hwmon[0-9]+: |raspberrypi-firmware soc:firmware: )?Under-?voltage detected!"
    last = probe(run, "journalctl", "-k", "-b", "--no-pager", "-n", "1", "-o", "cat", "-g", pattern)
    if re.match(pattern, last):
        return "Low earlier"
    return "Normal" if alarm is False or bits is not None else None


MOUNTINFO = Path("/proc/self/mountinfo")


def storage(run):
    """Space on the two image partitions and signs of trouble this boot."""
    result = {}
    try:
        mounts = MOUNTINFO.read_text().splitlines()
    except (OSError, UnicodeError):
        mounts = []
    for name, path in (("system", "/"), ("boot", "/boot/firmware")):
        # ProtectSystem=strict makes / read-only inside our unit. Read the
        # underlying superblock flags, not the unit's per-mount restrictions.
        for line in reversed(mounts):
            mount, _, fs = line.partition(" - ")
            if mount.split()[4:5] != [path] or len(fs.split()) < 3:
                continue
            flags = fs.split()[2].split(",")
            try:
                stat = os.statvfs(path)
            except OSError:
                break
            result[name] = dict(free=stat.f_bavail * stat.f_frsize,
                                total=stat.f_blocks * stat.f_frsize, readOnly="ro" in flags)
            break
    # No filenames or device identifiers leave the Pi.
    pattern = (r"EXT4-fs (error|warning)|FAT-fs .*([Ee]rror|read-only|not properly unmounted|corrupt)|"
               r"I/O error.*mmcblk|mmc[0-9]+: (error|timeout|Timeout)")
    last = probe(run, "journalctl", "-k", "-b", "--no-pager", "-n", "1", "-o", "cat", "-g", pattern)
    result["warning"] = bool(re.search(pattern, last))
    return result


def snapshot(run):
    unit = probe(run, "systemctl", "show", "tftpush.service", "-p", "ActiveState,InvocationID,NRestarts")
    props = dict(line.split("=", 1) for line in unit.splitlines() if "=" in line)
    state = props.get("ActiveState")
    restarts = props.get("NRestarts", "")
    service = {"active": "Running", "activating": "Starting", "deactivating": "Stopping",
               "inactive": "Stopped", "failed": "Failed"}.get(state)
    phone, tft = links(run, props.get("InvocationID", "")) if state == "active" else (None, None)
    usb = dongle_present()
    if usb is False:
        phone = "No dongle"
    return dict(version=__version__, service=service, restarts=int(restarts) if re.fullmatch(r"\d{1,9}", restarts) else None,
                bluetooth=bluetooth(run), dongle=usb, phone=phone, tft=tft,
                temperature=thermal.read_temp(), power=power_status(run), synced=daynight.clock_synced(),
                uptime=int(time.clock_gettime(time.CLOCK_BOOTTIME)), build=build_id(), storage=storage(run))
