#!/bin/bash
# Shipped inside auto-update.pkg. Runs on the Pi as root during a self-update, after the
# new files are in place and before tftpush restarts. Put the one-off steps the NEXT
# release needs here: new apt packages, new units to enable, old files to remove.
# It must be safe to run more than once (a Pi may skip releases). A non-zero exit rolls
# the whole update back.   Environment: OLD_VERSION, NEW_VERSION.
# tftpush is stopped while this runs and the Wi-Fi was just handed back to NetworkManager:
# wait for it (nm-online -q -t 30) before anything that needs the internet.
set -euo pipefail

systemctl enable tftpush.service tftpush-bootconf.service >/dev/null 2>&1 || true
# Running from now on, not only from the next boot (a Pi updated from a build without it).
systemctl enable --now tftpush-update.timer >/dev/null 2>&1 || true

# Battery clock module (DS3231): found by itself at the next boot (tftpush-rtc load). It
# needs hwclock to read and set the module. No internet now? Not worth a rollback: the
# next update tries again, and until then the kernel still reads the module at boot.
if ! command -v hwclock >/dev/null 2>&1; then
    nm-online -q -t 30 || true
    { apt-get -q update && apt-get -q -y --no-install-recommends install util-linux-extra; } >/dev/null 2>&1 \
        && echo "hwclock installed (util-linux-extra)" \
        || echo "could not install util-linux-extra now: the next update tries again"
fi
chmod 755 /usr/local/sbin/tftpush-rtc 2>/dev/null || true
systemctl daemon-reload || true
systemctl enable tftpush-rtc.service >/dev/null 2>&1 || true
systemctl enable --now tftpush-rtc-save.timer >/dev/null 2>&1 || true

# Example, for a release that needs a new package:
#   dpkg -s foo >/dev/null 2>&1 || {
#       apt-get -q update && apt-get -q -y --no-install-recommends install foo; }
