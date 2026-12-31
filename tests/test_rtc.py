"""tftpush-rtc load: a DS3231 battery clock module is found at boot with no setup, kept in
config.txt once found, and left alone when RTC=off or when GPIO 2/3 are used for something
else. Runs the real shell script against fake dtoverlay / hwclock commands."""
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "image/rootfs/usr/local/sbin/tftpush-rtc"
BEGIN = "# >>> tftpush rtc (tools/setup-pi.sh)"
STOCK = "# stock config\ndtparam=audio=on\n[all]\narm_boost=1\n"


@pytest.fixture
def pi(tmp_path):
    """A fake Pi: config.txt, bmw-carplay.txt, a log of commands, and a chip switch."""
    log = tmp_path / "calls.log"
    dev = tmp_path / "rtc0"
    dtoverlay = tmp_path / "dtoverlay"
    # Loading the overlay creates the device only when a chip "is wired" (CHIP=1).
    dtoverlay.write_text(f"""#!/bin/bash
echo "dtoverlay $*" >> {log}
if [ "$1" = -r ]; then rm -f {dev}; exit 0; fi
[ "${{CHIP:-0}}" = 1 ] && touch {dev}
exit 0
""")
    hwclock = tmp_path / "hwclock"
    hwclock.write_text(f'#!/bin/bash\necho "hwclock $*" >> {log}\nexit 0\n')
    for f in (dtoverlay, hwclock):
        f.chmod(0o755)
    cfg = tmp_path / "config.txt"
    cfg.write_text(STOCK)
    conf = tmp_path / "bmw-carplay.txt"
    conf.write_text("WIFI_COUNTRY=CA\r\n")

    class Pi:
        pass

    p = Pi()
    p.cfg, p.conf, p.dev, p.log, p.hwclock = cfg, conf, dev, log, hwclock
    p.calls = lambda: log.read_text().splitlines() if log.exists() else []

    def run(*args, chip=False, **env):
        e = dict(os.environ, RTC_DEV=str(dev), CFG=str(cfg), CONF=str(conf),
                 DTOVERLAY=str(dtoverlay), HWCLOCK=str(hwclock),
                 RTC_WAIT="0", RTC_PROBE_WAIT="1", CHIP="1" if chip else "0")
        e.update(env)
        r = subprocess.run(["bash", str(SCRIPT), *(args or ("load",))], env=e,
                           capture_output=True, text=True, timeout=20)
        assert r.returncode == 0, r.stderr
        return r.stdout

    p.run = run
    return p


def test_a_new_module_is_found_kept_in_config_txt_and_read(pi):
    out = pi.run(chip=True)
    assert "clock module found" in out
    text = pi.cfg.read_text()
    assert text.startswith(STOCK)                     # nothing of the user's is lost
    assert f"{BEGIN}\n[all]\ndtoverlay=i2c-rtc,ds3231\n# <<< tftpush rtc\n" in text
    assert "dtoverlay i2c-rtc ds3231" in pi.calls()
    assert any("--hctosys" in c for c in pi.calls())
    assert (pi.cfg.parent / "config.txt.bak-tftpush").read_text() == STOCK


def test_no_module_unloads_the_driver_and_changes_nothing(pi):
    out = pi.run(chip=False)
    assert "no clock module" in out
    assert pi.cfg.read_text() == STOCK
    assert pi.calls() == ["dtoverlay i2c-rtc ds3231", "dtoverlay -r i2c-rtc"]


def test_once_in_config_txt_the_kernel_clock_is_used_without_probing(pi):
    pi.run(chip=True)
    pi.log.unlink()
    pi.run(chip=True)                  # the device is there from the start (kernel driver)
    assert not any(c.startswith("dtoverlay") for c in pi.calls())
    assert pi.cfg.read_text().count(BEGIN) == 1


def test_module_removed_after_it_was_found(pi):
    pi.run(chip=True)
    pi.dev.unlink()
    pi.log.unlink()
    out = pi.run(chip=False)
    assert "module removed or not wired" in out
    assert pi.calls() == []


def test_rtc_off_skips_the_probe_and_removes_the_block(pi):
    pi.run(chip=True)
    pi.dev.unlink()
    pi.log.unlink()
    pi.conf.write_text("WIFI_COUNTRY=CA\r\nRTC = \"OFF\"\r\n")
    out = pi.run(chip=True)
    assert "RTC=off" in out
    assert pi.cfg.read_text().rstrip("\n") == STOCK.rstrip("\n")
    assert pi.calls() == []


@pytest.mark.parametrize("line", ["dtoverlay=gpio-shutdown",
                                  "dtoverlay=gpio-shutdown,gpio_pin=3,active_low=1",
                                  "dtoverlay=gpio-poweroff,gpiopin=2"])
def test_gpio_2_or_3_used_for_the_clean_shutdown_is_not_probed(pi, line):
    pi.cfg.write_text(STOCK + line + "\n")
    out = pi.run(chip=True)
    assert "GPIO 2/3" in out
    assert pi.calls() == []


def test_a_shutdown_pin_elsewhere_still_lets_the_module_be_found(pi):
    pi.cfg.write_text(STOCK + "dtoverlay=gpio-shutdown,gpio_pin=17,active_low=1,gpio_pull=up\n")
    assert "clock module found" in pi.run(chip=True)


def test_a_hand_written_driver_line_is_left_alone(pi):
    pi.cfg.write_text(STOCK + "dtoverlay=i2c-rtc,ds3231\n")
    pi.dev.touch()
    pi.run()
    assert pi.cfg.read_text() == STOCK + "dtoverlay=i2c-rtc,ds3231\n"
    assert any("--hctosys" in c for c in pi.calls())


def test_missing_hwclock_does_not_fail_the_boot(pi):
    pi.dev.touch()
    out = pi.run(HWCLOCK="/nonexistent/hwclock")
    assert "hwclock is missing" in out
    pi.run("save", HWCLOCK="/nonexistent/hwclock", SYNCED_FLAG=str(pi.dev))


def test_save_only_after_an_internet_sync(pi):
    pi.dev.touch()
    assert "not synced" in pi.run("save", SYNCED_FLAG=str(pi.cfg.parent / "nope"))
    assert "module set" in pi.run("save", SYNCED_FLAG=str(pi.cfg))
    assert any("--systohc" in c for c in pi.calls())


def test_probe_can_overlap_bluetooth_but_precedes_clock_consumers():
    units = SCRIPT.parents[3] / "etc/systemd/system"
    rtc = (units / "tftpush-rtc.service").read_text().splitlines()
    daemon = (units / "tftpush.service").read_text().splitlines()

    def targets(lines, key):
        # systemd allows repeating a dependency directive.
        return {name for line in lines if line.startswith(key + "=")
                for name in line.partition("=")[2].split()}

    # sysinit pulls in the probe. With default dependencies disabled it
    # doesn't have to wait for it, so basic.target and BlueZ can start.
    assert "sysinit.target" in targets(rtc, "WantedBy")
    assert "DefaultDependencies=no" in rtc
    before = targets(rtc, "Before")
    assert before.isdisjoint({"sysinit.target", "basic.target", "bluetooth.service"})
    assert {"tftpush.service", "time-sync.target", "NetworkManager.service"} <= before
    assert "Type=oneshot" in rtc
    assert "/boot/firmware" in targets(rtc, "RequiresMountsFor")
    assert "local-fs.target" in targets(rtc, "After")
    assert "bluetooth.service" in targets(daemon, "After")
