"""Exercise the Pi's updater without touching the host clock or contacting GitHub."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not shutil.which("flock"), reason="Pi updater needs flock")

ROOTFS = Path(__file__).resolve().parents[1] / "image/rootfs"
UPDATER = ROOTFS / "usr/local/sbin/tftpush-update"
UNIT = ROOTFS / "etc/systemd/system/tftpush-update.service"


@pytest.fixture
def pi(tmp_path):
    def stub(name, body):
        script = tmp_path / name
        script.write_text("#!/bin/bash\nset -eu\n" + body + "\n")
        script.chmod(0o755)

    stub("id", "echo 0")
    stub("nmcli", 'if [ ! -f offline ]; then echo bmw-carplay-wifi:802-11-wireless:activated; fi')
    stub("curl", """echo curl >> calls
echo '{"tag_name":"v1.0"}'""")
    # Simulate each second and check that the updater lock stays free.
    stub("sleep", """
[ "$1" = 1 ]
[ -f "$STATE/lock" ]
flock -n "$STATE/lock" true
echo sleep >> calls
case "$EVENT" in
    sync) touch "$SYNCED_FLAG" ;;
    ride) mkdir -p "$SYS_NET/p2p-wlan0-0"; touch "$SYNCED_FLAG" ;;
    disconnect) touch offline "$SYNCED_FLAG" ;;
    disable) echo AUTO_UPDATE=off > "$CONF"; touch "$SYNCED_FLAG" ;;
esac""")
    (tmp_path / "pub").touch()
    (tmp_path / "VERSION").write_text("1.0")
    (tmp_path / "calls").touch()
    (tmp_path / "state").mkdir()

    def run(*args, background=False, event=""):
        env = dict(PATH=f"{tmp_path}:{os.environ['PATH']}", APP=str(tmp_path), CONF="settings",
                   PUBKEY="pub", STATE="state", SYS_NET="net", SYNCED_FLAG="synced", EVENT=event)
        if background:
            for line in UNIT.read_text().splitlines():
                if line.startswith("Environment="):
                    key, value = line.removeprefix("Environment=").split("=", 1)
                    env[key] = value
        result = subprocess.run(["bash", UPDATER, *(args or ("--download",))], cwd=tmp_path,
                                env=env, capture_output=True, text=True, timeout=8)
        assert result.returncode == 0, (result.stdout, result.stderr)
        return (tmp_path / "calls").read_text().splitlines()

    return run


def test_power_up_never_waits_or_contacts_github_before_sync(pi):
    assert pi() == []


def test_background_waits_without_holding_the_lock(pi):
    assert pi(background=True, event="sync") == ["sleep", "curl"]


def test_missing_sync_defers_without_failing_the_service(pi):
    assert pi(background=True) == ["sleep"] * 60


@pytest.mark.parametrize("event", ["ride", "disconnect", "disable"])
def test_recheck_before_using_the_radio(pi, event):
    assert pi(background=True, event=event) == ["sleep"]


@pytest.mark.parametrize("background", [False, True])
def test_already_synced_checks_immediately(pi, tmp_path, background):
    (tmp_path / "synced").touch()
    assert pi(background=background) == ["curl"]


@pytest.mark.parametrize("args", [("--check",), ("--download", "--force")])
def test_manual_check_and_force_are_unchanged(pi, args):
    assert pi(*args) == ["curl"]


@pytest.mark.parametrize("blocked", ["ride", "offline", "disabled"])
def test_no_background_wait_when_updates_are_ineligible(pi, tmp_path, blocked):
    if blocked == "ride":
        (tmp_path / "net/p2p-wlan0-0").mkdir(parents=True)
    elif blocked == "offline":
        (tmp_path / "offline").touch()
    else:
        (tmp_path / "settings").write_text("AUTO_UPDATE=off")
    assert pi(background=True) == []
