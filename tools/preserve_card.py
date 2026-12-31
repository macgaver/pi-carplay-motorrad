#!/usr/bin/env python3
"""Save and restore Pi CarPlay state between flashes of the same Pi (Linux, offline)."""
import argparse
import os
from pathlib import Path
import re
import stat
import tempfile
from zipfile import BadZipFile, ZipFile

CONFIG = "bootfs/bmw-carplay.txt"
PHOTO = "rootfs/var/lib/tftpush-web/background.jpg"
TFT = "rootfs/var/lib/tftpush/tft-address"
BLUEZ = "rootfs/var/lib/bluetooth"
ADDRESS = r"[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}"
BOND = re.compile(rf"{BLUEZ}/{ADDRESS}/(?:settings|identity|{ADDRESS}/(?:info|attributes|ccc|gatt))")
FORMAT = b"Pi CarPlay private backup v1"
LIMIT = 32 * 1024 * 1024
MAX_FILES = 256


def check(condition, error):
    if not condition:
        raise ValueError(error)


def image_name(raw):
    image = ""
    for line in raw.decode("utf-8-sig").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip().upper() == "IMAGE":
            image = value.strip().strip("\"'")
    if not image:
        return None
    check(re.fullmatch(r"[\w -][\w .()-]*\.(?:png|jpe?g)", image, re.I),
          "Only a PNG or JPEG filename directly on bootfs is supported for IMAGE.")
    return "bootfs/" + image


def validate(files):
    check(CONFIG in files and files[CONFIG], "Missing boot settings.")
    check(len(files) <= MAX_FILES and sum(map(len, files.values())) <= LIMIT, "Backup too large.")
    image = image_name(files[CONFIG])
    check(not image or image in files, "The configured IMAGE file is missing.")
    for name, data in files.items():
        check(name in (CONFIG, TFT, PHOTO, image) or BOND.fullmatch(name), "Unexpected backup entry.")
        check(data or name.endswith(("/ccc", "/attributes", "/gatt")), "Empty settings file.")
    if TFT in files:
        check(re.fullmatch(ADDRESS, files[TFT].decode().strip()), "Invalid remembered TFT address.")


def regular(path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    check(stat.S_ISREG(mode), "Refusing a link or special file.")
    return True


def directory(path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    check(stat.S_ISDIR(mode), "Refusing a link or unexpected directory entry.")
    return True


def location(card, name):
    volume, relative = name.split("/", 1)
    path = card[volume]
    for part in relative.split("/")[:-1]:
        path = path / part
        directory(path)
    return path / relative.split("/")[-1]


def check_card(boot, root):
    card = {"bootfs": boot.resolve(strict=True), "rootfs": root.resolve(strict=True)}
    check(not root.samefile("/") and not boot.samefile("/") and not root.samefile(boot),
          "Use the two partitions of an offline Pi card.")
    check(regular(location(card, CONFIG)) and regular(location(card, "rootfs/opt/tftpush/VERSION")),
          "Expected Pi CarPlay bootfs and rootfs.")
    return card


def bond_names(card):
    base = location(card, BLUEZ)
    if not directory(base):
        return
    for adapter in base.iterdir():
        if re.fullmatch(ADDRESS, adapter.name) and directory(adapter):
            for entry in adapter.iterdir():
                prefix = f"{BLUEZ}/{adapter.name}/{entry.name}"
                if BOND.fullmatch(prefix):
                    yield prefix
                elif re.fullmatch(ADDRESS, entry.name) and directory(entry):
                    for item in entry.iterdir():
                        if BOND.fullmatch(prefix + "/" + item.name):
                            yield prefix + "/" + item.name


def collect(card):
    files = {}
    remaining = LIMIT

    def add(name):
        nonlocal remaining
        path = location(card, name)
        if regular(path):
            with path.open("rb") as source:
                data = source.read(remaining + 1)
            remaining -= len(data)
            check(remaining >= 0 and len(files) < MAX_FILES, "Backup too large.")
            files[name] = data

    add(CONFIG)
    image = image_name(files[CONFIG])
    if image:
        add(image)
    add(PHOTO)
    add(TFT)
    for name in bond_names(card):
        add(name)
    validate(files)
    return files


def read_archive(path):
    check(regular(path), "Missing private backup.")
    check(path.stat().st_size <= LIMIT + 1024 * 1024, "Archive too large.")
    files = {}
    remaining = LIMIT
    with ZipFile(path) as archive:
        check(archive.comment == FORMAT, "Wrong backup format.")
        for entry in archive.infolist():
            remaining -= entry.file_size
            check(not entry.compress_type and entry.filename not in files and remaining >= 0
                  and len(files) < MAX_FILES, "Unexpected or oversized archive entry.")
            files[entry.filename] = archive.read(entry)
    validate(files)
    return files


def save_archive(path, files):
    validate(files)
    # Exclusive creation with owner-only access, even with a permissive umask.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as output:
        check(not os.fstat(fd).st_mode & 0o077, "Use a private filesystem with Unix permissions.")
        with ZipFile(output, "w") as archive:
            archive.comment = FORMAT
            for name, data in files.items():
                archive.writestr(name, data)
        output.flush()
        os.fsync(output.fileno())
    check(read_archive(path) == files, "Backup verification failed.")


def restore(card, files):
    validate(files)
    # Preflight all paths before writing anything. Refuse to replace existing
    # bonds or a different image. An interrupted restore can be retried.
    for name in (TFT, PHOTO, *bond_names(card), *files):
        target = location(card, name)
        if name != CONFIG and regular(target):
            check(name in files and target.stat().st_size == len(files[name])
                  and target.read_bytes() == files[name], "Conflicting state. Use a freshly flashed card.")
    for name in sorted(files, key=lambda n: n == CONFIG):
        target = location(card, name)
        if name != CONFIG and target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
            stage = Path(tmp.name)
            try:
                tmp.write(files[name])
                tmp.flush()
                os.fsync(tmp.fileno())
                os.replace(stage, target)
            finally:
                stage.unlink(missing_ok=True)
    check(collect(card) == files, "Restore verification failed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("backup", "restore"))
    parser.add_argument("archive", type=Path, help="private local file outside both card partitions")
    parser.add_argument("--boot", required=True, type=Path, help="mounted bootfs")
    parser.add_argument("--root", required=True, type=Path, help="mounted rootfs")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        card = check_card(args.boot, args.root)
        archive = args.archive.resolve()
        check(not any(archive.is_relative_to(p) for p in card.values()), "Keep backups off the card.")
        check(not any((p / ".git").is_file() or (p / ".git/HEAD").exists() for p in archive.parents),
              "Keep backups outside repositories.")
        if args.operation == "backup":
            files = collect(card)
            save_archive(args.archive, files)
        else:
            files = read_archive(args.archive)
            restore(card, files)
    except (OSError, ValueError, RuntimeError, BadZipFile) as exc:
        # Do not print credentials, filenames from the card or Bluetooth addresses.
        detail = str(exc) if type(exc) is ValueError else type(exc).__name__
        parser.exit(1, f"Could not complete {args.operation} ({detail}). Keep the original card and backup.\n")
    print(f"Verified {args.operation} of {len(files)} files. Keep the archive private.")


if __name__ == "__main__":
    main()
