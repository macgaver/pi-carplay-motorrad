# Keep your settings when reflashing

Use this optional Linux tool when replacing the whole image on the **same Raspberry Pi**.
Normal application updates leave the card settings in place.

You need Python 3.11 or newer, access to both mounted partitions and the project checkout.
Run the commands from the checkout. The examples use sudo to read the root-only pairing
files and restore them with the correct ownership. Replace the two mount paths with
the actual locations on your computer. Check them again after flashing.

## Before erasing the card

1. Shut down the Pi, remove power and put the card in your Linux computer.
2. Mount the card’s FAT boot partition and ext4 root partition. Check their paths with
   `lsblk -f`. Use a trusted card and a private local filesystem for the backup.
3. Pick a new backup name outside the card, repositories and cloud storage.

```sh
sudo python3 tools/preserve_card.py backup "$HOME/pi-carplay-private.zip" \
    --boot /mnt/bootfs --root /mnt/rootfs
```

Wait for **Verified backup**. If the command fails, keep the original card intact.
The file is owner-only and **unencrypted**. It contains Wi-Fi and dashboard passwords
and Bluetooth pairing keys. Never upload it or include it in a support report.

## Before the first boot

Unmount both partitions and write the new image as usual. Remount the freshly written
card on the computer. The following command replaces its default `bmw-carplay.txt`.

```sh
sudo python3 tools/preserve_card.py restore "$HOME/pi-carplay-private.zip" \
    --boot /mnt/bootfs --root /mnt/rootfs
```

Wait for **Verified restore**, safely eject both partitions and boot the Pi. Keep the
backup until you have checked the settings and reconnected to the bike. If restoring
is interrupted, retry with the same archive or start from a fresh image.

## What moves

- The full boot settings file, including comments, custom controls and unknown keys.
  New options missing from this file use the new software’s defaults.
- The remembered TFT, BlueZ adapter identity and saved device bonds. The bike also
  needs to remember the pairing. A replacement Bluetooth adapter can require pairing again.
- The dashboard background JPEG, when present, and a PNG or JPEG named by `IMAGE`
  directly on the boot partition. Move other image layouts manually before reflashing.

The tool omits logs, captures, SSH keys and the dashboard certificate. Verify the new
certificate before signing in. It checks archive integrity, accepts only known paths
and refuses conflicting saved state. Use only your own trusted archive. The limit is
256 files and 32 MiB. The tool never flashes, formats or boots a device.
