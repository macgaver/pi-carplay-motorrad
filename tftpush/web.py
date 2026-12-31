"""Optional home Wi-Fi settings page. Separate from the Bluetooth and video loops."""
import asyncio
import base64
from contextlib import nullcontext
from datetime import datetime, timezone
from functools import lru_cache
import hmac
import importlib.util
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import subprocess
import tempfile
import threading
import time

from . import __version__, backgrounds, bike_shutdown, bt, cards, web_health, wifi
from .auto import Bluez, normalise_addr, parse_config
from .carplay_input import ACTIONS, BINDINGS, overrides
from .daynight import parse_location

CONFIG = Path("/boot/firmware/bmw-carplay.txt")
REMEMBERED = Path("/var/lib/tftpush/tft-address")
STATE = Path("/var/lib/tftpush-web")
REBOOT_MARKER = Path("/run/tftpush-web/reboot-required")
UPDATE_LOCK = Path("/var/lib/tftpush/update/lock")
CHOICES = {
    "PHONE_ICONS": ("off", "on"),
    "TFT_BACKGROUND": (*backgrounds.PRESETS, "custom"),
    "ZOOM": ("small", "normal", "large"),
    "SMALL_NAV_VIEW": ("left", "center", "right"),
    "CARPLAY_NIGHT": ("0", "1", "auto"),
    "CARPLAY_AUDIO": ("on", "off"),
    "PAIRING": ("auto", "always", "off"),
    "AUTO_UPDATE": ("on", "any", "off"),
    "BIKE_SHUTDOWN": bike_shutdown.MODES,
    "BIKE_SHUTDOWN_DELAY": bike_shutdown.DELAYS,
    "RTC": ("auto", "off"),
}
MAP_FIELDS = {"MAP_" + key: key for key in BINDINGS}
FIELDS = (*CHOICES, *MAP_FIELDS, "TFT_PIN", "BT_NAME", "LOCATION", "CARPLAY_STALE", "PAIRING_WINDOW")
_LOCK = threading.Lock()
_KEY = secrets.token_bytes(32)
_photo_revision = b""


def command(*args, timeout=5):
    return subprocess.check_output(args, text=True, errors="replace", timeout=timeout,
                                   stderr=subprocess.DEVNULL)


def home_address():
    """Only the profile built from WIFI_SSID, never WIFI2_SSID or Wi-Fi Direct."""
    try:
        profiles = command("nmcli", "-t", "-f", "NAME,TYPE,STATE,DEVICE", "connection", "show", "--active")
        for line in profiles.splitlines():
            match = re.fullmatch(r"bmw-carplay-wifi:802-11-wireless:activated:([\w.-]+)", line)
            if match:
                dev = match[1]
                addresses = command("ip", "-o", "-4", "addr", "show", "dev", dev, "scope", "global")
                for addr in addresses.splitlines():
                    ip = ipaddress.IPv4Interface(addr.split()[3])
                    if not ip.ip.is_unspecified:
                        return dev, ip
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        pass
    return None


def password(cfg):
    value = cfg.get("WEB_PASSWORD", "")
    if re.fullmatch(r"[ -~]{12,128}", value) and value not in (cfg.get("WIFI_PASSWORD"), cfg.get("WIFI2_PASSWORD")):
        return value
    return None


def pin_id(address):
    # Use a service-local selection ID. Never accept a browser-supplied address.
    return hmac.digest(_KEY, b"tft:" + address.encode(), "sha256").hex()


def settings(cfg):
    values = {k: cfg.get(k, "on") for k in FIELDS}
    values["PHONE_ICONS"] = cfg.get("PHONE_ICONS", "off")
    values["TFT_BACKGROUND"] = cfg.get("TFT_BACKGROUND", "sunset")
    # Expose only known action names, never arbitrary text from the file.
    bindings = overrides(cfg.get("KEYMAP", ""))
    for field, key in MAP_FIELDS.items():
        action = bindings.get(key)
        values[field] = "" if action is None else action if action in ACTIONS else "custom"
    address = normalise_addr(cfg["TFT_ADDR"])
    values["TFT_PIN"] = pin_id(address) if address and cfg["PAIRING"] == "off" else ""
    return values


async def paired_tfts(configured):
    """Read existing bonds only. Never scan, connect to a bike or change trust."""
    try:
        remembered = normalise_addr(REMEMBERED.read_text())
    except (OSError, UnicodeError):
        remembered = None
    async with asyncio.timeout(2):
        bluez = await Bluez.connect()
        try:
            if not await bluez.owner():
                raise ConnectionError("Bluetooth unavailable")
            paired = await bluez.paired()
        finally:
            bluez.bus.disconnect()
    return {pin_id(addr): addr for _, address, name, _ in paired
            if (addr := normalise_addr(address)) and
            (addr in (remembered, configured) or bt.TFT_NAME_RE.match(name or ""))}


class PairingsUnavailable(Exception):
    pass


def pin_choices(cfg):
    try:
        return asyncio.run(paired_tfts(normalise_addr(cfg["TFT_ADDR"])))
    except Exception as exc:
        raise PairingsUnavailable from exc


def revision(raw):
    # Bind each form to the exact file it read, including settings outside the form.
    return hmac.digest(_KEY, _photo_revision + raw, "sha256").hex()


def edit(raw, changes):
    text = raw.decode("utf-8-sig")
    config = parse_config(text)
    current = settings(config)
    if not isinstance(changes, dict) or not changes.keys() <= current.keys():
        raise ValueError("Unknown setting.")
    for key, value in changes.items():
        if not isinstance(value, str) or not value.isprintable() or value != value.strip():
            raise ValueError("Remove control characters and spaces at the ends.")
        if key in CHOICES and value not in CHOICES[key]:
            raise ValueError("Choose an option from the list.")
        if key == "BT_NAME" and (not 1 <= len(value) <= 40 or value[0] in "\"'"):
            raise ValueError("Use a Bluetooth name of 1 to 40 characters without leading quotes.")
        if key in ("PAIRING_WINDOW", "CARPLAY_STALE") and not re.fullmatch(r"[0-9]{1,5}", value):
            raise ValueError("Enter a whole number of seconds from 0 to 99999.")
        if key == "LOCATION" and value and not parse_location(value):
            raise ValueError("Enter a valid latitude and longitude.")
    if changes.keys() & MAP_FIELDS.keys():
        changes = changes.copy()
        bindings = {key: changes.pop(field) for field, key in MAP_FIELDS.items() if field in changes}
        if any(value and value not in ACTIONS for value in bindings.values()):
            raise ValueError("Choose a handlebar action from the list.")
        # Remove every old occurrence of just the edited keys. Keep hand-written
        # raw codes and future keys intact, including their original spelling.
        current["KEYMAP"] = config["KEYMAP"]
        parts = [part for part in config["KEYMAP"].split(",")
                 if part.strip() and part.partition("=")[0].strip().upper() not in bindings]
        parts.extend(f"{key}={value}" for key, value in bindings.items() if value)
        changes["KEYMAP"] = ",".join(parts)
    if changes.keys() & {"LOCATION", "CARPLAY_NIGHT"}:
        cfg = current | changes
        if cfg["CARPLAY_NIGHT"] == "auto" and not parse_location(cfg["LOCATION"]):
            raise ValueError("Automatic dark mode needs a latitude and longitude.")

    if "TFT_PIN" in changes:
        changes = changes.copy()
        selected = changes.pop("TFT_PIN")
        mode = "off" if selected else "auto"
        if changes.get("PAIRING", mode) != mode:
            raise ValueError("Pinning requires pairing off. Unpin to return to automatic pairing.")
        if selected:
            address = pin_choices(config).get(selected)
            if not address:
                raise ValueError("This TFT is no longer paired. Reopen Bluetooth and try again.")
        elif current["TFT_PIN"]:
            address = ""
        else:
            raise ValueError("No TFT is pinned.")
        current["TFT_ADDR"] = config["TFT_ADDR"]
        changes.update(TFT_ADDR=address, PAIRING=mode)
    elif current["TFT_PIN"] and changes.get("PAIRING", "off") != "off":
        raise ValueError("Unpin the TFT before changing pairing mode.")

    # Last assignment wins. Keep comments, other settings, BOM and line endings intact.
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    for key, value in changes.items():
        if value == current[key]:
            continue
        for i in reversed(range(len(lines))):
            left, sep, _ = lines[i].partition("=")
            if sep and left.strip().upper() == key:
                ending = lines[i][len(lines[i].rstrip("\r\n")):]
                lines[i] = f"{left}={value}{ending}"
                break
        else:
            if lines and not lines[-1].endswith(("\n", "\r")):
                lines.append(newline)
            lines.append(f"{key}={value}{newline}")
    return "".join(lines).encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8")


def save(path, raw, changes):
    data = edit(raw, changes)
    if raw == data:
        return raw
    return replace_file(path, raw, data)


def replace_file(path, raw, data):
    # Same filesystem so rename works on bootfs. Do not leave credential backups.
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        if (path.read_bytes() if path.exists() else None) != raw:
            raise FileExistsError
        os.replace(tmp.name, path)
        directory = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return data


def save_photo(raw, changes, encoded):
    """Replace the single private photo only after validating the entire request."""
    global _photo_revision
    if (not isinstance(encoded, str) or not isinstance(changes, dict)
            or changes.get("TFT_BACKGROUND") != "custom" or len(json.dumps(changes)) > 4096):
        raise ValueError("Choose a new TFT photo.")
    config = edit(raw, changes)
    try:
        data = base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise ValueError("Invalid photo data.") from exc
    jpeg = backgrounds.normalize(data)
    path = backgrounds.PHOTO
    previous = path.read_bytes() if path.exists() else None
    replace_file(path, previous, jpeg)
    try:
        if config != raw:
            replace_file(CONFIG, raw, config)
    except OSError:
        if previous is None:
            path.unlink(missing_ok=True)
        else:
            replace_file(path, jpeg, previous)
        raise
    # Replacing a custom photo may leave the text settings unchanged.
    _photo_revision = secrets.token_bytes(16)


def preview(name):
    choice = backgrounds.selected(name)
    if name == "custom" and not isinstance(choice, bytes):
        return None
    out = io.BytesIO()
    backgrounds.background(choice, 768, 186).save(out, "JPEG", quality=88)
    return out.getvalue()


def recent_errors(cfg):
    # Python's logging.basicConfig writes severity in MESSAGE, not journald PRIORITY.
    try:
        logs = command("journalctl", "-r", "-n", "500", "--no-pager", "-o", "json",
                       "--output-fields=MESSAGE,PRIORITY", "-u", "tftpush.service",
                       "-u", "tftpush-bootconf.service", "-u", "tftpush-update.service")
    except (OSError, subprocess.SubprocessError):
        return None
    events = []
    for line in logs.splitlines():
        try:
            entry = json.loads(line)
            msg = entry["MESSAGE"]
            if not isinstance(msg, str):
                continue
            match = re.search(r"\btftpush[.\w]* (WARNING|ERROR|CRITICAL) (.*)", msg)
            if match:
                level, msg = match.groups()
            elif int(entry["PRIORITY"]) <= 4:
                level = "WARNING" if str(entry["PRIORITY"]) == "4" else "ERROR"
            elif re.search(r"(?i)\b(failed|bad signature|rolled back|could not|error)\b", msg):
                level = "ERROR"
            else:
                continue
            stamp = datetime.fromtimestamp(int(entry["__REALTIME_TIMESTAMP"]) / 1e6, timezone.utc)
        except (ValueError, KeyError, TypeError, OverflowError, OSError):
            continue
        for key, value in cfg.items():
            if value and "PASSWORD" in key:
                msg = msg.replace(value, "[hidden]")
        if re.search(r"(?i)(password|passphrase|\bpin\b|psk|passkey|authorization|credentials)", msg):
            msg = "Sensitive log entry hidden."
        events.append(dict(time=stamp.isoformat(), level=level, message=msg[:360]))
        if len(events) == 20:
            break
    return events


APP_ICONS = {f"/icon-{size}.png": size for size in (180, 192, 512)}
MANIFEST = {
    "name": "Pi CarPlay", "short_name": "Pi CarPlay", "display": "standalone",
    "id": "/", "start_url": "/", "scope": "/",
    "theme_color": "#10081d", "background_color": "#10091d",
    "icons": [{"src": path, "sizes": f"{size}x{size}", "type": "image/png"}
              for path, size in APP_ICONS.items() if size >= 192],
}


@lru_cache(maxsize=3)
def app_icon(size):
    image = cards.backdrop(size, size)
    mark = cards.wordmark("Pi", size // 2)
    mark = mark.crop(mark.getbbox())
    mark.thumbnail((size * 2 // 3, size * 2 // 3))
    image.paste(mark, ((size - mark.width) // 2, (size - mark.height) // 2), mark)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


@lru_cache(maxsize=3)
def banner(path):
    out = io.BytesIO()
    if path == "/logo.png":
        cards.wordmark("Pi CarPlay", 128).save(out, "PNG")
    elif path == "/mobile.jpg":
        cards.backdrop(780, 120).save(out, "JPEG", quality=91)
    else:
        cards.backdrop(1600, 112).save(out, "JPEG", quality=91)
    return out.getvalue()


async def bluetooth_idle():
    # A read-only BlueZ snapshot, only on a confirmed device action. Never take a radio.
    bluez = await Bluez.connect()
    try:
        objects = await bluez.objects()
        return bluez.adapter_path in objects and not any(
            interfaces["org.bluez.Device1"]["Connected"].value
            for interfaces in objects.values() if "org.bluez.Device1" in interfaces
        )
    finally:
        bluez.bus.disconnect()


async def bike_idle(home_iface):
    # With USB Wi-Fi, home Wi-Fi may still be up during a ride. Some adapters
    # join the bike on the parent interface without creating a p2p-* device.
    if any(dev.name.startswith("p2p-") for dev in wifi.SYS_NET.iterdir()):
        return False
    for iface in wifi.list_ifaces(wifi.SYS_NET):
        if iface.name != home_iface:
            state = (wifi.SYS_NET / iface.name / "operstate").read_text().strip()
            if state != "down":
                return False
    return await asyncio.wait_for(bluetooth_idle(), timeout=3)


def run_when_idle(home_iface, action):
    import fcntl

    try:
        idle = asyncio.run(bike_idle(home_iface))
    except Exception:  # A missing adapter or a D-Bus error is not proof of an idle bike.
        return 503, "Cannot verify the bike is disconnected. Try again later."
    if not idle:
        return 409, "Disconnect the bike and Bluetooth devices first."
    try:
        # Hold the updater's lock through the request. The web service cannot
        # create files in the updater directory on a fresh image.
        with UPDATE_LOCK.open("rb") if UPDATE_LOCK.exists() else nullcontext() as lock:
            if lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            action()
    except BlockingIOError:
        return 409, "An update is in progress. Try again later."
    except (OSError, subprocess.SubprocessError):
        return 503, "The Pi could not complete the request. Try again later."
    return 200, ""


def clock_ms():
    return time.time_ns() // 1_000_000


def sync_clock(unix_ms, received_ns):
    # Only the short-lived helper can change the clock. Account for time spent
    # checking the network, Bluetooth and update lock before starting it.
    elapsed_ms = (time.monotonic_ns() - received_ns) // 1_000_000
    seconds, millis = divmod(unix_ms + elapsed_ms, 1000)
    command("systemctl", "start", f"tftpush-clock@{seconds}.{millis:03d}.service")
    elapsed_ms = (time.monotonic_ns() - received_ns) // 1_000_000
    if abs(clock_ms() - (unix_ms + elapsed_ms)) > 2000:
        raise OSError("Clock did not match after setting it")


class Handler(BaseHTTPRequestHandler):
    def handle(self):
        try:
            super().handle()
        except (ssl.SSLError, ConnectionError, TimeoutError):
            pass  # Browser closed the connection or declined the local certificate.

    def log_message(self, *args):
        pass

    def reply(self, code, body, mime="application/json"):
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        self.send_response(code)
        if code == 401:
            self.send_header("WWW-Authenticate", 'Basic realm="Pi CarPlay"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        received_ns = time.monotonic_ns()
        host = self.headers.get("Host", "")
        try:
            with _LOCK:
                # A browser loads several assets and panels at once. Run one
                # nmcli check at a time within the web unit's task budget,
                # and recheck every request even after waiting for a save.
                if host != self.server.host or home_address() != self.server.home:
                    return self.reply(403, {"error": "Home Wi-Fi required."})
                raw = CONFIG.read_bytes()
                cfg = parse_config(raw.decode("utf-8-sig"))
                pw = password(cfg)
                auth = self.headers.get("Authorization", "").encode("latin1")
                if not pw or not hmac.compare_digest(auth, b"Basic " + base64.b64encode(f"pi:{pw}".encode())):
                    return self.reply(401, {"error": "Sign in to Pi CarPlay."})
                if self.command == "POST":
                    return self.update(host, raw, received_ns)
                if self.path == "/api":
                    return self.reply(200, dict(settings=settings(cfg), version=__version__, revision=revision(raw),
                                                rebootRequired=self.server.reboot_required,
                                                hasPhoto=backgrounds.PHOTO.is_file(),
                                                phoneIcons=importlib.util.find_spec("tftpush.indicators") is not None))
            if self.path.startswith("/preview/"):
                name = self.path.removeprefix("/preview/")
                data = preview(name) if name in CHOICES["TFT_BACKGROUND"] else None
                if data is None:
                    return self.reply(404, {"error": "Unknown background."})
                return self.reply(200, data, "image/jpeg")
            if self.path == "/pairings":
                choices = pin_choices(cfg)
                return self.reply(200, {"tfts": [{"id": key, "suffix": addr[-5:]}
                                                  for key, addr in choices.items()]})
            if self.path == "/clock":
                return self.reply(200, {"unix_ms": clock_ms()})
            if self.path == "/health":
                return self.reply(200, self.server.health())
            if self.path == "/rides":
                history = self.server.rides()
                if history is None:
                    return self.reply(503, {"error": "Ride history unavailable."})
                return self.reply(200, {"rides": history})
            if self.path == "/errors":
                return self.reply(200, dict(events=recent_errors(cfg)))
            if self.path == "/app.webmanifest":
                return self.reply(200, MANIFEST, "application/manifest+json")
            if self.path in APP_ICONS:
                return self.reply(200, app_icon(APP_ICONS[self.path]), "image/png")
            if self.path in ("/sunset.jpg", "/mobile.jpg", "/logo.png"):
                return self.reply(200, banner(self.path), "image/png" if self.path.endswith("png") else "image/jpeg")
            assets = {"/": ("web.html", "text/html"), "/web.css": ("web.css", "text/css"),
                      "/web.js": ("web.js", "text/javascript")}
            if self.path in assets:
                file, mime = assets[self.path]
                return self.reply(200, Path(__file__).with_name(file).read_bytes(), mime + "; charset=utf-8")
            return self.reply(404, {"error": "Page not found."})
        except PairingsUnavailable:
            return self.reply(503, {"error": "Cannot check paired TFTs. Try again later."})
        except FileExistsError:
            return self.reply(409, {"error": "Settings changed elsewhere. Reload before saving."})
        except (OSError, UnicodeError):
            return self.reply(503, {"error": "Cannot access settings. Check the boot partition."})

    do_POST = do_GET

    def update(self, host, raw, received_ns):
        if (self.path not in ("/api", "/reboot", "/shutdown", "/clock", "/photo") or self.headers.get("Origin") != "https://" + host
                or self.headers.get_content_type() != "application/json" or "Transfer-Encoding" in self.headers):
            return self.reply(403, {"error": "Use the local settings page."})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            limit = 704 * 1024 if self.path == "/photo" else 4096
            if not 0 < size <= limit:
                raise ValueError
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError
        except (ValueError, RecursionError):
            return self.reply(400, {"error": "Invalid settings request."})
        if data.get("revision") != revision(raw):
            raise FileExistsError
        if self.server.power_pending:
            return self.reply(409, {"error": "A power action is already in progress."})
        if self.path in ("/reboot", "/shutdown"):
            shutdown = self.path == "/shutdown"
            confirm = "shutdown" if shutdown else "reboot"
            if data != {"revision": revision(raw), "confirm": confirm}:
                return self.reply(400, {"error": "Confirm the chosen power action."})
            action = "poweroff" if shutdown else "reboot"
            status, error = run_when_idle(self.server.home[0], lambda: command("systemctl", "--no-block", action))
            if error:
                return self.reply(status, {"error": error})
            self.server.power_pending = True
            return self.reply(202, {"shutting_down" if shutdown else "rebooting": True})
        if self.path == "/clock":
            unix_ms = data.get("unix_ms")
            # Only integer milliseconds between 2020 and 2100 UTC. The Pi's
            # clock may be months out, so don't use it to validate the date.
            if (set(data) != {"revision", "confirm", "unix_ms"} or data["confirm"] != "sync-time"
                    or type(unix_ms) is not int or not 1577836800000 <= unix_ms < 4102444800000):
                return self.reply(400, {"error": "Confirm a valid browser date and time."})
            status, error = run_when_idle(self.server.home[0], lambda: sync_clock(unix_ms, received_ns))
            if error:
                return self.reply(status, {"error": error})
            return self.reply(200, {"unix_ms": clock_ms()})
        try:
            changes = data.get("changes")
            if self.path == "/photo":
                status, error = run_when_idle(self.server.home[0], lambda: save_photo(raw, changes, data.get("photo")))
                if error:
                    return self.reply(status, {"error": error})
                result = CONFIG.read_bytes()
            else:
                if isinstance(changes, dict) and changes.get("TFT_BACKGROUND") == "custom" and not backgrounds.PHOTO.is_file():
                    raise ValueError("Upload a photo first.")
                result = save(CONFIG, raw, changes)
        except ValueError as exc:
            return self.reply(400, {"error": str(exc)})
        if (result != raw or self.path == "/photo") and not self.server.reboot_required:
            self.server.reboot_required = True
            try:
                REBOOT_MARKER.touch()
            except OSError:
                # The save succeeded. Retain the reminder for this listener.
                pass
        return self.reply(200, dict(revision=revision(result), rebootRequired=self.server.reboot_required))


def tls_context(state, ip):
    cert, key = state / "cert.pem", state / "key.pem"
    if not (cert.exists() and key.exists()):
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                        "-nodes", "-keyout", key, "-out", cert, "-days", "3650", "-subj", "/CN=Pi CarPlay",
                        "-addext", f"subjectAltName=IP:{ip}"], check=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    return context


class WebServer(ThreadingHTTPServer):
    def __init__(self, home, context, port=443):
        self.home = home
        self.power_pending = False
        self.reboot_required = REBOOT_MARKER.is_file()
        self._health_lock = threading.Lock()
        self._health_until = 0.0
        self._rides_lock = threading.Lock()
        self._rides_until = 0.0
        self.context = context
        address = str(home[1].ip)
        super().__init__((address, port), Handler)
        self.host = address + ("" if port == 443 else f":{self.server_port}")

    def health(self):
        # Coalesce simultaneous refreshes without holding the settings lock.
        with self._health_lock:
            if time.monotonic() >= self._health_until:
                self._health = web_health.snapshot(command)
                self._health_until = time.monotonic() + 2
            return self._health

    def rides(self):
        # Lazy, bounded and shared between tabs. No background collection.
        from . import rides

        with self._rides_lock:
            if time.monotonic() >= self._rides_until:
                self._rides = rides.snapshot(command)
                self._rides_until = time.monotonic() + 15
            # Early journal entries can predate clock sync. Recompute the current
            # boot date on every read, including cache hits after a clock change.
            if not self._rides:
                return self._rides
            boot = int(clock_ms() / 1000 - time.monotonic())
            return [dict(ride, date=boot) if ride["current"] else ride for ride in self._rides]

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, self.home[0].encode() + b"\0")
        super().server_bind()

    def verify_request(self, request, client_address):
        return ipaddress.IPv4Address(client_address[0]) in self.home[1].network

    def get_request(self):
        conn, addr = super().get_request()
        conn.settimeout(6)
        return self.context.wrap_socket(conn, server_side=True, do_handshake_on_connect=False), addr


def main():
    if not password(parse_config(CONFIG.read_text(encoding="utf-8-sig"))):
        return
    home = home_address()
    if home:
        with WebServer(home, tls_context(STATE, str(home[1].ip))) as server:
            print(f"Pi CarPlay settings at https://{server.host}/", flush=True)
            server.serve_forever()


if __name__ == "__main__":
    main()
