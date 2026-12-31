"""Read ride history on demand from the Pi's existing, size-limited journal."""
import json
from pathlib import Path
import re
import subprocess

BOOT = Path("/proc/sys/kernel/random/boot_id")
KEEP = 10
LIMIT = 60
KEY_LIMIT = 24

# Only return fixed labels, counts and times. No raw messages or identifiers.
MESSAGES = {
    "bike_shutdown INFO countdown started:": "Bike links lost · shutdown countdown started",
    "bike_shutdown INFO would shut down": "Monitor only · would shut down now",
    "bike_shutdown INFO shutdown requested": "Automatic shutdown requested",
    "bike_shutdown INFO cancelled: update busy": "Shutdown cancelled · update busy",
    "bike_shutdown INFO cancelled: link returned": "Shutdown cancelled · link returned",
    "bike_shutdown INFO cancelled:": "Shutdown countdown cancelled",
    "bike_shutdown WARNING shutdown skipped:": "Shutdown skipped · check failed",
    "carplay INFO CarPlay: zoom ": "CarPlay service started",
    "bt INFO advertising ": "Bluetooth profile registered",
    "auto INFO Bluetooth name ": "Bluetooth checks started",
    "auto WARNING Bluetooth startup:": "Bluetooth setup failed",
    "auto ERROR Bluetooth startup:": "Bluetooth setup failed",
    "auto WARNING the TFT takes the Bluetooth link": "Bluetooth recovery requested",
    "auto WARNING the TFT still ignores us": "Bluetooth recovery requested",
    "auto WARNING session failed:": "TFT connection failed",
    "auto INFO session ended;": "TFT session ended",
    "p2p INFO joined group on ": "Bike Wi-Fi joined",
    "session INFO announcement from ": "TFT announced on Wi-Fi",
    "session INFO mySPIN session ready": "TFT display ready",
    "session INFO first frame sent": "First picture sent to TFT",
    "session WARNING TFT shows our app but asks for no picture": "TFT did not request a picture",
    "carlinkit INFO no Carlinkit dongle on USB": "No USB dongle detected",
    "carlinkit INFO dongle: starting": "USB dongle starting",
    "carlinkit INFO dongle: waiting": "USB dongle waiting for phone",
    "carlinkit INFO dongle: absent": "USB dongle unavailable",
    "carlinkit INFO no phone after ": "Phone pairing requested",
    "carlinkit INFO no phone on the dongle;": "Phone reconnect requested",
    "carlinkit INFO dongle: connected": "Phone connected to dongle",
    "carlinkit INFO phone disconnected from the dongle": "Phone disconnected from dongle",
    "carlinkit WARNING dongle link failed:": "USB dongle link failed",
    "carplay WARNING no new CarPlay picture": "CarPlay picture stalled",
    "carplay INFO CarPlay picture is moving again": "CarPlay picture resumed",
    "thermal WARNING thermal: Pi is hot:": "High temperature",
    "thermal WARNING thermal: Pi cooled down": "Temperature recovered",
}


PHONE_EVENTS = {
    "BT_PAIR_START": ("Phone Bluetooth pairing started", False),
    "BT_CONNECTED": ("Phone Bluetooth connected", False),
    "BT_DISCONNECTED": ("Phone Bluetooth disconnected", False),
    "WIFI_CONNECTED": ("Phone Wi-Fi connected", False),
    "WIFI_DISCONNECTED": ("Phone Wi-Fi disconnected", False),
    "DEVICE_NOT_FOUND": ("Phone not found by dongle", True),
    "CONNECT_DEVICE_FAILED": ("Phone connection failed at dongle", True),
}


STAGES = {
    "connecting": "Connecting to TFT",
    "credentials": "Exchanging Bluetooth credentials",
    "wifi": "Joining bike Wi-Fi",
    "streaming": "TFT session started",
}


# Independent paths can complete in either order. Keep the first observation
# of each stage even when later retries push it out of the displayed event list.
BOOT_STAGES = {
    "CarPlay service started", "Bluetooth profile registered", "Bluetooth checks started",
    "USB dongle starting", "USB dongle waiting for phone", "Phone connected to dongle",
    STAGES["connecting"], "Bike Wi-Fi joined", "TFT display ready", "First picture sent to TFT",
}


# systemd's SD_MESSAGE_UNIT_STARTING / UNIT_STARTED. PID 1 supplies these
# structured fields even when the human-readable journal is translated.
STARTING = "7d4958e842da4a758f6c1cdc7b36dcc5"
STARTED = "39f53479d3a045ac8e11786248231fbf"
UNIT_STAGES = {
    "local-fs.target": {STARTED: "Local filesystems mounted"},
    "tftpush-rtc.service": {STARTING: "Clock check started", STARTED: "Clock check finished"},
    "sysinit.target": {STARTED: "System initialised"},
    "bluetooth.service": {STARTING: "BlueZ starting", STARTED: "BlueZ ready"},
    "tftpush.service": {STARTED: "TFT service launched"},
    "NetworkManager.service": {STARTED: "NetworkManager started"},
}
UNIT_LABELS = {label for stages in UNIT_STAGES.values() for label in stages.values()}


def classify(message, kernel):
    """Yield fixed event descriptions with their warning status."""
    if kernel:
        if re.match(r"^(?:hwmon hwmon[0-9]+: |raspberrypi-firmware soc:firmware: )?Under-?voltage detected!", message):
            yield "Low voltage detected", True
        return
    _, sep, text = message.partition("tftpush.")
    if not sep:
        return
    if match := re.fullmatch(r"auto INFO stage: (connecting|credentials|wifi|streaming)", text):
        yield STAGES[match[1]], False
    elif text.startswith("carlinkit INFO dongle command "):
        event = PHONE_EVENTS.get(text.removeprefix("carlinkit INFO dongle command "))
        if event:
            yield event
    elif text.startswith("thermal WARNING thermal: now: "):
        if "under-voltage" in text:
            yield "Low voltage detected", True
        if "throttled" in text:
            yield "Pi throttling detected", True
    else:
        for prefix, label in MESSAGES.items():
            if text.startswith(prefix):
                yield label, " INFO " not in prefix and "cooled down" not in prefix
                return


# Stage markers identify where an attempt stopped, not the cause. USB and
# iPhone state changes run independently of the Bluetooth/Wi-Fi handshake.
TFT_PHASES = {
    STAGES["connecting"]: "Bluetooth connection",
    STAGES["credentials"]: "Bluetooth credential exchange",
    STAGES["wifi"]: "bike Wi-Fi setup",
    "Bike Wi-Fi joined": "TFT discovery on Wi-Fi",
    "TFT announced on Wi-Fi": "display connection",
    STAGES["streaming"]: "display connection",
    "TFT display ready": "first picture request",
    "First picture sent to TFT": "picture streaming",
}
KEY = re.compile(r"session INFO key (WHEEL [+-]|UP|DOWN|LEFT|RIGHT|OK|BACK) +(PRESS|RELEASE|CLICK|LONG_PRESS|ABORT)")


def records(lines):
    """Keep the newest boots, then process entries in arrival order within each."""
    boots = {}
    for line in lines:
        try:
            entry = json.loads(line)
            boot = entry["_BOOT_ID"]
            message = entry["MESSAGE"]
            at_ms = int(entry["__MONOTONIC_TIMESTAMP"]) // 1000
            stamp = int(entry["__REALTIME_TIMESTAMP"]) // 1_000_000
            if (not re.fullmatch("[0-9a-f]{32}", boot) or not isinstance(message, str)
                    or not 0 <= at_ms <= 10**12 or not 0 <= stamp <= 10**10):
                continue
        except (ValueError, TypeError, KeyError, OverflowError):
            continue
        if boot not in boots and len(boots) == KEEP:
            continue
        if entry.get("_PID") == "1":
            unit, event = entry.get("UNIT"), entry.get("MESSAGE_ID")
            if isinstance(unit, str) and isinstance(event, str):
                label = UNIT_STAGES.get(unit, {}).get(event)
                if label:
                    boots.setdefault(boot, []).append((at_ms, stamp, label, False, None, None))
            continue
        kernel = entry.get("_TRANSPORT") == "kernel"
        key = None if kernel else KEY.fullmatch(message.partition("tftpush.")[2])
        if key:
            boots.setdefault(boot, []).append((at_ms, stamp, None, False, key.groups(), None))
        for label, warning in classify(message, kernel):
            invocation = entry.get("_SYSTEMD_INVOCATION_ID")
            boots.setdefault(boot, []).append((at_ms, stamp, label, warning, None, invocation))
    return boots


def summarize(lines, current):
    result = []
    for boot, entries in records(lines).items():
        last_ms, stamp = entries[0][:2]
        ride = dict(current=boot == current, date=max(0, stamp - last_ms // 1000), first=None, warnings=0,
                    attempts=0, events=[], keys=[], links={}, boot_ms={}, key_count=0)
        phase = invocation = None
        for at_ms, _, label, warning, key, service in reversed(entries):
            at = at_ms // 1000
            if label in BOOT_STAGES or label in UNIT_LABELS:
                ride["boot_ms"].setdefault(label, at_ms)
                if label in UNIT_LABELS:
                    continue  # Boot context only. Leave ride events and link state alone.
            if key:
                # A session entry is the received input. The separate CarPlay
                # log can repeat the same key or omit it when no phone is paired.
                ride["keys"].append(dict(at=at, key=key[0].replace(" ", ""), action=key[1]))
                continue
            if service and service != invocation:
                phase, invocation = None, service
            if label == STAGES["connecting"]:
                ride["attempts"] += 1
            if label == "First picture sent to TFT":
                ride["first"] = at if ride["first"] is None else min(ride["first"], at)
            if label == "TFT connection failed":
                if phase:
                    label = "TFT session failed during " + phase
                phase = None
            elif label in ("TFT session ended", "Bluetooth setup failed", "Bluetooth checks started"):
                phase = None
            elif label in TFT_PHASES:
                phase = TFT_PHASES[label]
            event = dict(at=at, label=label, warning=warning)
            ride["warnings"] += int(warning)
            ride["events"].append(event)
            if warning and label.startswith(("USB ", "Bluetooth ", "TFT ", "CarPlay ", "Phone ")):
                ride["last_warning"] = event
            if label == "Phone connected to dongle":
                ride["links"]["USB"] = dict(event, label="USB dongle connected")
                ride["links"]["iPhone"] = event
            elif label.startswith(("USB ", "No USB")):
                ride["links"]["USB"] = event
            elif label.startswith(("Phone ", "CarPlay picture")):
                ride["links"]["iPhone"] = event
            elif label in TFT_PHASES or label.startswith(("Bluetooth ", "TFT ")):
                ride["links"]["TFT"] = event
        ride["total"] = len(ride["events"])
        ride["key_count"] = len(ride["keys"])
        ride["events"] = ride["events"][-LIMIT:][::-1]
        ride["keys"] = ride["keys"][-KEY_LIMIT:][::-1]
        result.append(ride)
    return result


def snapshot(run):
    # Bound the input itself instead of searching the entire journal for rare
    # matches. Include high-priority kernel records for short supply dips.
    try:
        current = BOOT.read_text().strip().replace("-", "")
        lines = run("journalctl", "-r", "-n", "1500", "--no-pager", "--quiet", "-o", "json",
                    "--output-fields=MESSAGE,_TRANSPORT,_SYSTEMD_INVOCATION_ID,_PID,UNIT,MESSAGE_ID",
                    "_SYSTEMD_UNIT=tftpush.service",
                    "+", "_PID=1", *("UNIT=" + unit for unit in UNIT_STAGES),
                    "MESSAGE_ID=" + STARTING, "MESSAGE_ID=" + STARTED,
                    "+", "_TRANSPORT=kernel", "PRIORITY=0", "PRIORITY=1", "PRIORITY=2",
                    "PRIORITY=3", "PRIORITY=4", timeout=2)
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return None
    return summarize(lines.splitlines(), current)
