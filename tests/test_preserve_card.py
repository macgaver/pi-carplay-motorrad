import stat
from zipfile import BadZipFile, ZipFile

import pytest

from tools import preserve_card as pc


def card(path):
    boot = path / "boot"
    root = path / "root"
    boot.mkdir(parents=True)
    (boot / "bmw-carplay.txt").write_bytes(b"WIFI_COUNTRY=\nKEYMAP=\n")
    (root / "opt/tftpush").mkdir(parents=True)
    (root / "opt/tftpush/VERSION").write_text("2.0.0")
    return pc.check_card(boot, root)


def populate(source):
    addr = "AA:BB:CC:DD:EE:FF"
    adapter = "11:22:33:44:55:66"
    device = f"{pc.BLUEZ}/{adapter}/{addr}"
    contents = {
        pc.CONFIG: (b"\xef\xbb\xbf# Test only\r\nWIFI_COUNTRY=CA\r\nWIFI_SSID=example\r\nWIFI_PASSWORD=dummy\r\n"
                    b"WEB_PASSWORD=example-only\r\nKEYMAP=WHEEL+=left,RIGHT_LONG=siri\r\n"
                    b"TFT_BACKGROUND=custom\r\nIMAGE=My Card.png\r\nCUSTOM=retain\r\n"),
        "bootfs/My Card.png": b"example image",
        pc.TFT: addr.encode() + b"\n",
        pc.PHOTO: b"private photo",
        f"{pc.BLUEZ}/{adapter}/settings": b"settings",
        f"{pc.BLUEZ}/{adapter}/identity": b"identity",
        f"{device}/info": b"dummy pairing",
        f"{device}/attributes": b"attributes",
    }
    extra = {"rootfs/var/lib/tftpush-web/key.pem": b"excluded",
             f"{pc.BLUEZ}/{adapter}/cache/{addr}": b"excluded",
             "rootfs/var/lib/tftpush/captures/log": b"excluded"}
    for name, data in (contents | extra).items():
        path = pc.location(source, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return contents


def test_private_round_trip_and_idempotent_restore(tmp_path):
    source, target = card(tmp_path / "old"), card(tmp_path / "fresh")
    expected = populate(source)
    archive = tmp_path / "private.zip"
    pc.save_archive(archive, pc.collect(source))
    assert stat.S_IMODE(archive.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        pc.save_archive(archive, expected)
    assert pc.read_archive(archive) == expected
    for _ in range(2):
        pc.restore(target, pc.read_archive(archive))
        assert pc.collect(target) == expected
        for name in expected:
            assert stat.S_IMODE(pc.location(target, name).stat().st_mode) == 0o600


def test_backup_before_pairing_or_custom_background(tmp_path):
    source = card(tmp_path)
    assert set(pc.collect(source)) == {pc.CONFIG}


@pytest.mark.parametrize("bad", ["rootfs/../oops", "bootfs/cmdline.txt", "rootfs/etc/passwd",
                                 "rootfs/var/lib/tftpush-web/key.pem", "/bootfs/bmw-carplay.txt"])
def test_reject_unexpected_members(tmp_path, bad):
    path = tmp_path / "private.zip"
    with ZipFile(path, "w") as z:
        z.comment = pc.FORMAT
        z.writestr(pc.CONFIG, "KEYMAP=")
        z.writestr(bad, "not allowed")
    with pytest.raises(ValueError):
        pc.read_archive(path)


@pytest.mark.parametrize("name", ["../photo.jpg", "/root/image.png", "missing.png", "cmdline.txt"])
def test_image_outside_boot_or_missing(tmp_path, name):
    source = card(tmp_path)
    pc.location(source, pc.CONFIG).write_text("IMAGE=" + name)
    with pytest.raises(ValueError):
        pc.collect(source)


def test_refuse_symlinks_and_conflicting_state_before_writing(tmp_path):
    source, target = card(tmp_path / "old"), card(tmp_path / "new")
    files = populate(source)
    config = pc.location(target, pc.CONFIG)
    before = config.read_bytes()
    photo = pc.location(target, pc.PHOTO)
    photo.parent.parent.mkdir(parents=True)
    photo.parent.symlink_to(tmp_path)
    with pytest.raises(ValueError):
        pc.restore(target, files)
    photo.parent.unlink()
    photo.parent.mkdir()
    photo.write_bytes(b"existing")
    with pytest.raises(ValueError):
        pc.restore(target, files)
    assert config.read_bytes() == before
    assert not pc.location(target, pc.TFT).exists()
    config.unlink()
    config.symlink_to(photo)
    with pytest.raises(ValueError):
        pc.collect(target)


def test_corruption_is_detected(tmp_path):
    files = populate(card(tmp_path))
    path = tmp_path / "state.zip"
    pc.save_archive(path, files)
    path.write_bytes(path.read_bytes().replace(b"dummy pairing", b"xxxxx pairing"))
    with pytest.raises(BadZipFile):
        pc.read_archive(path)


def test_cli_keeps_backup_off_card_and_out_of_git(tmp_path):
    import subprocess
    import sys

    source = card(tmp_path / "old")
    expected = populate(source)
    target = card(tmp_path / "fresh")

    def run(action, path, mounts):
        proc = subprocess.run([sys.executable, pc.__file__, action, path,
                               "--boot", mounts["bootfs"], "--root", mounts["rootfs"]],
                              capture_output=True, text=True)
        assert "dummy" not in proc.stdout + proc.stderr
        return proc.returncode

    archive = tmp_path / "private.zip"
    assert run("backup", source["bootfs"] / "bad.zip", source) != 0
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".git/HEAD").write_text("ref: refs/heads/main")
    assert run("backup", repo / "bad.zip", source) != 0
    assert run("backup", archive, source) == 0
    assert run("restore", archive, target) == 0
    assert pc.collect(target) == expected
