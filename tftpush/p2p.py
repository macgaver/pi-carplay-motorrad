"""Join the TFT's Wi-Fi Direct group as a client with the WPS PIN it handed over.

Uses wpa_supplicant's P2P support through wpa_cli when the adapter lists `P2P-client`
under `iw phy` supported interface modes. Adapters without it (TP-Link Archer T3U,
rtw88_8822bu, 2026-12-16) join as a plain Wi-Fi client instead: on the air the group is an
ordinary WPA2 network named DIRECT-..., and Wi-Fi Direct lets such "legacy" clients in
with WPS and the same PIN.
"""
from __future__ import annotations

import asyncio
import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("tftpush.p2p")


@dataclass(frozen=True)
class Joined:
    interface: str
    go_address: str
    local_ip: str | None


async def _wpa(iface: str, *args: str, timeout: float = 10.0) -> str:
    proc = await asyncio.create_subprocess_exec(
        "wpa_cli", "-i", iface, *args,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    text = out.decode(errors="replace").strip()
    log.debug("wpa_cli %s -> %s", " ".join(args), text)
    return text


async def _peers_named(iface: str, name: str) -> str | None:
    peers = (await _wpa(iface, "p2p_peers")).split()
    for mac in peers:
        info = await _wpa(iface, "p2p_peer", mac)
        m = re.search(r"^device_name=(.*)$", info, re.M)
        if m and m.group(1).strip() == name:
            return mac
    return None


def _joined_on_parent(status: str) -> bool:
    """wpa_cli status of the parent interface says it is in the TFT's group. Some drivers
    report mode=P2P client; the Edimax EW-7811Un (rtl8192cu, 2026-12-15) reports
    mode=station with the group's DIRECT-... SSID, and was taken for "not joined"."""
    if "wpa_state=COMPLETED" not in status:
        return False
    return bool(re.search(r"^mode=P2P", status, re.M) or re.search(r"^ssid=DIRECT-", status, re.M))


async def _group_iface(timeout: float, fallback: str | None = None) -> str | None:
    """The group interface: a new `p2p-*` netdev, or `fallback` itself on drivers that
    run the group on the parent interface (wpa_state=COMPLETED, mode=P2P client)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        proc = await asyncio.create_subprocess_exec("ip", "-o", "link", stdout=asyncio.subprocess.PIPE)
        out, _ = await proc.communicate()
        m = re.search(r"\d+:\s+(p2p-(?!dev-)[^:@\s]+)", out.decode())
        if m:
            return m.group(1)
        if fallback and _joined_on_parent(await _wpa(fallback, "status")):
            return fallback
        await asyncio.sleep(0.3)
    return None


def _phy_of(iface: str) -> str | None:
    name = iface.removeprefix("p2p-dev-")
    try:
        return Path(f"/sys/class/net/{name}/phy80211/name").read_text().strip()
    except OSError:
        return None


async def supports_p2p(iface: str) -> bool:
    """The adapter can be a Wi-Fi Direct client. Unknown (no iw, no phy) counts as yes:
    that is the path every adapter took before the plain-client fallback existed."""
    phy = _phy_of(iface)
    if phy is None or not shutil.which("iw"):
        return True
    proc = await asyncio.create_subprocess_exec("iw", "phy", phy, "info", stdout=asyncio.subprocess.PIPE)
    out, _ = await proc.communicate()
    return _lists_p2p_client(out.decode(errors="replace"))


def _lists_p2p_client(info: str) -> bool:
    m = re.search(r"Supported interface modes:\n((?:\s+\* .*\n?)+)", info)
    return m is None or "P2P-client" in m.group(1)


def _mac_in(name: str) -> str | None:
    m = re.search(r"([0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5})", name)
    return m.group(1).lower() if m else None


def _find_group_bss(scan_results: str, group: str, mac: str | None) -> str | None:
    """BSSID of the TFT's group in `wpa_cli scan_results`: by its SSID, else by the MAC in
    its device name (the Edimax saw bssid == that MAC), else the only DIRECT- network."""
    rows = []
    for line in scan_results.splitlines():
        cols = line.split("\t")
        if len(cols) >= 5 and re.fullmatch(r"[0-9a-f:]{17}", cols[0]):
            rows.append((cols[0], cols[4]))
    for bssid, ssid in rows:
        if group and ssid == group:
            return bssid
    for bssid, ssid in rows:
        if mac and bssid == mac:
            return bssid
    direct = [b for b, ssid in rows if ssid.startswith("DIRECT-")]
    return direct[0] if not group and len(direct) == 1 else None


async def _join_as_plain_client(device_name: str, pin: str, iface: str, group: str,
                                find_timeout: float, connect_timeout: float) -> tuple[str, str]:
    iface = iface.removeprefix("p2p-dev-")
    mac = _mac_in(device_name)
    log.info("%s has no Wi-Fi Direct; joining %s as a plain Wi-Fi client with WPS", iface, group or device_name)
    await _wpa(iface, "remove_network", "all")
    loop = asyncio.get_running_loop()
    deadline = loop.time() + find_timeout
    bssid = None
    while bssid is None:
        await _wpa(iface, "scan")
        await asyncio.sleep(2.5)
        bssid = _find_group_bss(await _wpa(iface, "scan_results"), group, mac)
        if bssid is None and loop.time() >= deadline:
            raise TimeoutError(f"Wi-Fi network {group or device_name!r} not found in {find_timeout:.0f} s")
    log.info("found %s at %s; WPS PIN join", group or device_name, bssid)
    res = await _wpa(iface, "wps_pin", bssid, pin)
    if "FAIL" in res:
        raise RuntimeError(f"wps_pin refused: {res}")
    deadline = loop.time() + connect_timeout
    while loop.time() < deadline:
        if _joined_on_parent(await _wpa(iface, "status")):
            return iface, bssid
        await asyncio.sleep(0.3)
    await _wpa(iface, "wps_cancel")
    raise TimeoutError(f"WPS join of {group or device_name!r} did not complete in {connect_timeout:.0f} s")


async def _ipv4_of(iface: str, timeout: float, poll: float = 0.3) -> str | None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        proc = await asyncio.create_subprocess_exec("ip", "-4", "-o", "addr", "show", iface, stdout=asyncio.subprocess.PIPE)
        out, _ = await proc.communicate()
        m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", out.decode())
        if m:
            return m.group(1)
        await asyncio.sleep(poll)
    return None


async def join(device_name: str, pin: str, iface: str = "wlan1", find_timeout: float = 45.0,
               connect_timeout: float = 45.0, group: str = "") -> Joined:
    if not shutil.which("wpa_cli"):
        raise RuntimeError("wpa_cli not found; install wpasupplicant")
    if not await supports_p2p(iface):
        net, mac = await _join_as_plain_client(device_name, pin, iface, group, find_timeout, connect_timeout)
        return await _with_address(net, mac)
    await _wpa(iface, "p2p_flush")
    await _wpa(iface, "p2p_find", str(int(find_timeout)))
    loop = asyncio.get_running_loop()
    deadline = loop.time() + find_timeout
    mac = None
    while loop.time() < deadline and mac is None:
        await asyncio.sleep(2)
        mac = await _peers_named(iface, device_name)
    if mac is None:
        await _wpa(iface, "p2p_stop_find")
        raise TimeoutError(f"Wi-Fi Direct peer {device_name!r} not found in {find_timeout:.0f} s")
    log.info("found %s at %s; joining with PIN", device_name, mac)
    # The TFT is the group owner and gave us its PIN: we enter it (keypad) and join its group.
    res = await _wpa(iface, "p2p_connect", mac, pin, "keypad", "join")
    if "FAIL" in res:
        res = await _wpa(iface, "p2p_connect", mac, pin, "keypad")
        if "FAIL" in res:
            raise RuntimeError(f"p2p_connect refused: {res}")
    net = await _group_iface(connect_timeout, fallback=iface)
    if net is None:
        raise TimeoutError("no p2p group interface appeared")
    return await _with_address(net, mac)


async def _with_address(group: str, mac: str) -> Joined:
    ip = await _ipv4_of(group, 3)
    if ip is None:
        log.info("no DHCP lease yet on %s; requesting one", group)
        # -G / -C resolv.conf: the TFT must never become our default route or DNS.
        # -A: skip the ARP duplicate-address probe before claiming the offered address --
        # this link is point-to-point to the TFT's own DHCP server, so there is no other
        # host to collide with and the probe (a few seconds of waiting) is pure dead time.
        if shutil.which("dhcpcd"):
            await asyncio.create_subprocess_exec("dhcpcd", "-4", "-A", "-G", "-C", "resolv.conf", group)
        elif shutil.which("dhclient"):
            await asyncio.create_subprocess_exec("dhclient", "-4", group)
        ip = await _ipv4_of(group, 30)
    log.info("joined group on %s, local IP %s", group, ip)
    return Joined(group, mac, ip)


async def leave(iface: str = "wlan1") -> None:
    try:
        await _wpa(iface, "p2p_group_remove", "*")
    except Exception:  # noqa: BLE001
        pass
    try:
        # A plain-client join (no Wi-Fi Direct) left a WPS-made network on the parent:
        # drop it so a USB adapter does not keep reconnecting to the TFT's old group.
        if not await supports_p2p(iface):
            await _wpa(iface.removeprefix("p2p-dev-"), "remove_network", "all")
    except Exception:  # noqa: BLE001
        pass
