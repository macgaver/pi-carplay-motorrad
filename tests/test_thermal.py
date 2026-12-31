import subprocess

from tftpush import thermal
from tftpush.thermal import ThermalWatch, describe, read_temp, read_throttled


def test_read_temp(tmp_path):
    f = tmp_path / "temp"
    f.write_text("61234\n")
    assert read_temp(f) == 61.234
    assert read_temp(tmp_path / "missing") is None


def test_read_throttled_from_sysfs_then_vcgencmd(tmp_path):
    f = tmp_path / "get_throttled"
    f.write_text("50005\n")
    assert read_throttled(f) == 0x50005

    def vcgencmd(argv, **kw):
        assert argv == ["vcgencmd", "get_throttled"]
        return subprocess.CompletedProcess(argv, 0, stdout="throttled=0x4\n")
    assert read_throttled(tmp_path / "missing", run=vcgencmd) == 0x4

    def missing(argv, **kw):
        raise FileNotFoundError(argv[0])
    assert read_throttled(tmp_path / "missing", run=missing) is None


def test_describe_now_and_since_boot():
    assert describe(0x50005) == ["under-voltage", "throttled"]
    assert describe(0x50005, now=False) == ["under-voltage", "throttled"]
    assert describe(0x80000, now=False) == ["soft temperature limit"]
    assert describe(0) == []


def test_warns_once_when_hot_and_once_when_cool_again():
    temps = iter([60.0, 76.0, 79.0, 72.0, 69.0])
    w = ThermalWatch(temp=lambda: next(temps), throttled=lambda: 0)
    assert w.sample() == []
    assert any("hot: 76.0" in m for m in w.sample())
    assert w.sample() == []          # still hot: no repeat
    assert w.sample() == []          # 72 is within the 5 C hysteresis
    assert any("cooled down" in m for m in w.sample())
    assert w.max_temp == 79.0


def test_under_voltage_is_reported_with_a_hint_and_kept_in_the_summary():
    bits = iter([0, 0x1, 0x1, 0x10000])
    w = ThermalWatch(temp=lambda: 50.0, throttled=lambda: next(bits))
    assert w.sample() == []
    msgs = w.sample()
    assert len(msgs) == 1 and "under-voltage" in msgs[0] and "power supply" in msgs[0]
    assert w.sample() == []          # no repeat while it lasts
    assert w.sample() == []          # gone now, only "since boot"
    assert "under-voltage" in w.summary() and "max 50.0 C" in w.summary()


def test_summary_when_all_is_well():
    w = ThermalWatch(temp=lambda: 55.5, throttled=lambda: 0)
    w.sample()
    assert w.summary() == "max 55.5 C; since power-up: no throttling or under-voltage"


def test_nothing_readable_is_quiet():
    w = ThermalWatch(temp=lambda: None, throttled=lambda: None)
    assert w.sample() == []
    assert "unknown" in w.summary()


def test_watch_survives_a_failing_read():
    import asyncio

    calls = []

    def boom():
        calls.append(1)
        raise RuntimeError("x")

    async def go():
        task = asyncio.create_task(thermal.watch(ThermalWatch(temp=boom, throttled=lambda: 0), every=0.01))
        await asyncio.sleep(0.05)
        assert not task.done()
        task.cancel()
    asyncio.run(go())
    assert len(calls) >= 2


def test_firmware_errors_never_imply_normal_voltage(tmp_path):
    path = tmp_path / "voltage"
    path.write_text("-1")
    for rc, out in [(1, "throttled=0x0"), (0, "error=0x0"), (0, "throttled=invalid")]:
        assert read_throttled(path, run=lambda *a, **kw: subprocess.CompletedProcess(a, rc, out)) is None
    w = ThermalWatch(temp=lambda: 40, throttled=lambda: None)
    w.sample()
    assert "throttling status unknown" in w.summary()


def test_power_cache_expires_by_boot_time_and_discards_bad_data(tmp_path, monkeypatch):
    path = tmp_path / "run" / "power"
    monkeypatch.setattr(thermal, "POWER_SAMPLE", path)
    monkeypatch.setattr(thermal.time, "clock_gettime", lambda clock: 120.0)
    thermal.publish_power(0x50005)
    assert thermal.cached_power() == 0x10001
    thermal.publish_power(None)
    assert not path.exists() and thermal.cached_power() is None
    for bad in ["", "0 0", "121 0", "120 -1", "nan 0", "120 2", "120 0 trailing"]:
        path.write_text(bad)
        assert thermal.cached_power() is None
    monkeypatch.setattr(thermal, "POWER_SAMPLE", path / "unwritable")
    thermal.publish_power(0)
    assert thermal.cached_power() is None


def test_monitor_publishes_dips_without_blocking_event_loop(tmp_path, monkeypatch):
    import asyncio
    import threading

    monkeypatch.setattr(thermal, "POWER_SAMPLE", tmp_path / "power")
    main = threading.get_ident()
    readings = iter([1, 0])

    def firmware():
        assert threading.get_ident() != main
        return next(readings, 0)

    async def run():
        monitor = ThermalWatch(temp=lambda: None, throttled=firmware)
        task = asyncio.create_task(thermal.watch(monitor, every=0.01))
        try:
            async with asyncio.timeout(2):
                while thermal.cached_power() != 0x10000:
                    await asyncio.sleep(0.01)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    asyncio.run(run())
