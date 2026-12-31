"""Optional, short-lived check after losing a working TFT display.

The USB supply gives no ignition signal. Treat a loss of both links as a
heuristic only. A missing device or a failed check must never mean "off".
"""
import asyncio
import fcntl
import logging
import subprocess
from pathlib import Path
import time

from . import wifi

log = logging.getLogger("tftpush.bike_shutdown")
UPDATE_LOCK = Path("/var/lib/tftpush/update/lock")
MODES = ("off", "monitor", "auto")
DELAYS = ("10", "15", "20", "25", "30")
# Allow for a lagging Bluetooth disconnect, but never act on a stale ride.
START_WINDOW = 10
MAX_GAP = 3


def policy(cfg):
    mode = cfg.get("BIKE_SHUTDOWN", "off")
    delay = cfg.get("BIKE_SHUTDOWN_DELAY", "15")
    if mode not in MODES or delay not in DELAYS:
        return "off", 15
    return mode, int(delay)


async def disconnected(bz, owner, address, interface):
    """Require a healthy controller and an explicit disconnected, paired TFT."""
    if not owner or bz.cycling or await bz.owner() != owner:
        raise ConnectionError
    devices = await bz.objects()
    adapter = devices[bz.adapter_path]["org.bluez.Adapter1"]
    tft = devices[bz.device_path(address)]["org.bluez.Device1"]
    if adapter["Powered"].value is not True or tft["Paired"].value is not True:
        raise ConnectionError
    if tft["Connected"].value is not False:
        return False
    # A P2P group may have vanished, but its parent radio must still exist.
    # Non-P2P adapters join on the parent. Only allow an up parent if it
    # has already returned to the configured home network.
    if any(dev.name.startswith("p2p-") for dev in wifi.SYS_NET.iterdir()):
        return False
    state = (wifi.SYS_NET / interface / "operstate").read_text().strip()
    if state == "down":
        return True
    if state != "up":
        return False
    code, profile = await wifi._sh("nmcli", "-g", "GENERAL.CONNECTION", "device", "show", interface, timeout=1)
    return code == 0 and profile.strip() == "bmw-carplay-wifi"


def request_shutdown(mode):
    # Create the same lock even on the first boot. Do not wait for an update
    # to finish and then power off based on an old disconnect.
    UPDATE_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with UPDATE_LOCK.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if mode == "monitor":
            log.info("would shut down (monitor only)")
        elif mode == "auto":
            subprocess.run(["systemctl", "--no-block", "poweroff"], check=True, timeout=3)
            log.info("shutdown requested")


async def watch(mode, delay, check, still_enabled):
    """Check only after a session sent a picture. Reconnect attempts continue."""
    started = last = time.monotonic()
    since = None
    try:
        while True:
            async with asyncio.timeout(2):
                idle = await check()
            now = time.monotonic()
            if now - last > MAX_GAP:
                log.info("cancelled: checks interrupted")
                return
            last = now
            if since is None:
                if now - started > START_WINDOW:
                    log.info("cancelled: links still active")
                    return
                if idle:
                    since = now
                    log.info("countdown started: %d s (%s)", delay, mode)
            elif not idle:
                log.info("cancelled: link returned")
                return
            elif now - since >= delay:
                if still_enabled():
                    request_shutdown(mode)
                else:
                    log.info("cancelled: settings changed")
                return
            await asyncio.sleep(1)
    except asyncio.CancelledError:
        log.info("cancelled: session changed")
        raise
    except BlockingIOError:
        log.info("cancelled: update busy")
    except Exception as exc:
        # Never let an unavailable radio, lock or power command stop CarPlay.
        log.warning("shutdown skipped: %s", type(exc).__name__)
