#!/bin/bash
# One-time setup of a Pi flashed from a release image, over SSH (Pi on the home network):
#   1. copy this checkout's tftpush package and the helper scripts below onto the Pi
#   2. bootloader: SD card first (BOOT_ORDER=0xf41): ~35 s faster power-up, see image/README.md
#   3. check that a USB Wi-Fi adapter, if plugged in, can do Wi-Fi Direct (P2P client)
#   4. optional, for an ignition-sense power supply: clean shutdown when the ignition goes off
#   5. optional, for a DS3231 battery clock module: the right time away from home
#
#   tools/setup-pi.sh pi@bmw-carplay.local [--no-eeprom] [--shutdown-pin N [--poweroff-pin M]] [--rtc [off]]
#
# --shutdown-pin N  GPIO (BCM number) the supply pulls LOW when the ignition goes off: the
#                   Pi shuts down cleanly (dtoverlay=gpio-shutdown). GPIO 3 (header pin 5)
#                   also wakes a halted Pi when pulled low again. Use what the supply's
#                   manual says. --shutdown-pin off removes it.
# --poweroff-pin M  only if the supply wants a signal from the Pi once it has halted
#                   (dtoverlay=gpio-poweroff): the Pi drives GPIO M high, then the supply cuts.
# --rtc             DS3231 on the I2C pins (header 1 3.3V, 3 SDA, 5 SCL, 9 GND): driver in
#                   config.txt, clock read at boot, internet time written back every 15 min
#                   (tftpush-rtc). It uses GPIO 2 and 3, so the shutdown pin must be another
#                   one (e.g. --shutdown-pin 17). --rtc off undoes it.
# Safe to run again. Reboots the Pi only if a boot setting changed.
set -euo pipefail
usage="usage: tools/setup-pi.sh pi@bmw-carplay.local [--no-eeprom] [--shutdown-pin N|off [--poweroff-pin M]] [--rtc [off]]"
HOST=${1:?$usage}; shift
EEPROM=1 SHUTDOWN_PIN='' POWEROFF_PIN='' RTC=''
while [ $# -gt 0 ]; do
  case "$1" in
    --no-eeprom) EEPROM=0 ;;
    --shutdown-pin) SHUTDOWN_PIN=${2:?$usage}; shift ;;
    --poweroff-pin) POWEROFF_PIN=${2:?$usage}; shift ;;
    --rtc) if [ "${2:-}" = off ]; then RTC=off; shift; else RTC=on; fi ;;
    *) echo "$usage"; exit 2 ;;
  esac
  shift
done
pin_ok() { [[ "$1" =~ ^[0-9]+$ ]] && [ "$1" -le 27 ]; }
if [ -n "$SHUTDOWN_PIN" ] && [ "$SHUTDOWN_PIN" != off ] && ! pin_ok "$SHUTDOWN_PIN"; then
  echo "--shutdown-pin: a GPIO number 0-27, or off"; exit 2; fi
if [ -n "$POWEROFF_PIN" ]; then
  pin_ok "$POWEROFF_PIN" || { echo "--poweroff-pin: a GPIO number 0-27"; exit 2; }
  { [ -n "$SHUTDOWN_PIN" ] && [ "$SHUTDOWN_PIN" != off ]; } || { echo "--poweroff-pin needs --shutdown-pin"; exit 2; }
  [ "$POWEROFF_PIN" != "$SHUTDOWN_PIN" ] || { echo "the two pins must differ"; exit 2; }
fi
if [ "$RTC" = on ]; then
  for pin in "$SHUTDOWN_PIN" "$POWEROFF_PIN"; do
    case "$pin" in 2|3) echo "GPIO $pin is the clock module's I2C pin: pick another (e.g. --shutdown-pin 17)"; exit 2 ;; esac
  done
fi
cd "$(dirname "$0")/.."
REBOOT=0
# A remote step exits 10 when it changed a boot setting (reboot needed), 0 when nothing to do.
after() {
  local rc=$1
  if [ "$rc" = 10 ]; then REBOOT=1
  elif [ "$rc" != 0 ]; then echo "that step failed (exit $rc); nothing after it was done"; exit 1; fi
}

# Root-owned helper scripts from image/rootfs that this checkout changes (deploy.sh copies
# only the Python package).
EXTRA=(usr/local/bin/tftpush-status usr/local/sbin/tftpush-rtc
       etc/systemd/system/tftpush-rtc.service etc/systemd/system/tftpush-rtc-save.service
       etc/systemd/system/tftpush-rtc-save.timer)


# The config.txt edit, run on the Pi (stdin of bash -s). Our lines sit between two markers
# and are replaced as a block; nothing else in the file is touched.
remote_config_txt() {
  cat <<'REMOTE'
set -e
cfg=${CFG:?}
SUDO=${SUDO-sudo}
begin="# >>> tftpush $MARK (tools/setup-pi.sh)"
end="# <<< tftpush $MARK"
new=$(awk -v b="$begin" -v e="$end" '$0==b{skip=1; next} $0==e{skip=0; next} !skip' "$cfg")
if [ -n "$BLOCK" ]; then new+=$'\n'"$begin"$'\n'"[all]"$'\n'"$BLOCK"$'\n'"$end"; fi
if [ "$new" = "$(cat "$cfg")" ]; then echo "config.txt: $MARK already set"; exit 0; fi
$SUDO cp "$cfg" "$cfg.bak-tftpush"
printf '%s\n' "$new" | $SUDO tee "$cfg" >/dev/null
sync
if [ -n "$BLOCK" ]; then echo "config.txt: $BLOCK" | tr '\n' ' '; echo; else echo "config.txt: $MARK lines removed"; fi
echo "(previous config.txt saved as $cfg.bak-tftpush)"
exit 10
REMOTE
}

echo "== 1. code and helper scripts -> $HOST"
for f in "${EXTRA[@]}"; do [ -f "image/rootfs/$f" ] || { echo "missing image/rootfs/$f"; exit 1; }; done
tar -cz --exclude=__pycache__ --exclude='*.pyc' tftpush -C image/rootfs "${EXTRA[@]}" | ssh "$HOST" "
  set -e
  tmp=\$(mktemp -d); trap 'rm -rf \"\$tmp\"' EXIT
  tar -C \"\$tmp\" -xzf -
  sudo mkdir -p /opt/tftpush
  sudo rm -rf /opt/tftpush/tftpush.new /opt/tftpush/tftpush.old
  sudo cp -r \"\$tmp/tftpush\" /opt/tftpush/tftpush.new
  sudo chown -R root:root /opt/tftpush/tftpush.new
  sudo mv /opt/tftpush/tftpush /opt/tftpush/tftpush.old
  sudo mv /opt/tftpush/tftpush.new /opt/tftpush/tftpush
  sudo python3 -m compileall -q /opt/tftpush/tftpush
  for f in ${EXTRA[*]}; do
    case \"\$f\" in etc/*) mode=644 ;; *) mode=755 ;; esac
    sudo install -D -o root -g root -m \"\$mode\" \"\$tmp/\$f\" \"/\$f\"
  done
  sudo systemctl daemon-reload
  echo \"installed: \$(find /opt/tftpush/tftpush -name '*.py' | wc -l) python files + helper scripts\"
  echo 'previous code kept in /opt/tftpush/tftpush.old'
  sudo systemctl restart tftpush && sleep 3 && echo \"tftpush: \$(systemctl is-active tftpush)\"
"

echo
echo "== 2. bootloader boot order"
if [ "$EEPROM" = 1 ]; then
  # shellcheck disable=SC2016
  ssh "$HOST" '
    set -e
    cur=$(sudo rpi-eeprom-config | sed -n "s/^BOOT_ORDER=//p")
    hdmi=$(sudo rpi-eeprom-config | sed -n "s/^DISABLE_HDMI=//p")
    if [ "$cur" = 0xf41 ] && [ "$hdmi" = 1 ]; then echo "already SD card first (BOOT_ORDER=0xf41)"; exit 0; fi
    echo "BOOT_ORDER is ${cur:-default}: setting 0xf41 (SD card first, then USB) and DISABLE_HDMI=1"
    conf=$(mktemp)
    sudo rpi-eeprom-config > "$conf"
    if grep -q "^BOOT_ORDER=" "$conf"; then sed -i "s/^BOOT_ORDER=.*/BOOT_ORDER=0xf41/" "$conf"
    else echo "BOOT_ORDER=0xf41" >> "$conf"; fi
    grep -q "^DISABLE_HDMI=" "$conf" || echo "DISABLE_HDMI=1" >> "$conf"
    sudo rpi-eeprom-config --apply "$conf"
    rm -f "$conf"
    echo "applied; written at the next reboot"
    exit 10
  ' && rc=0 || rc=$?
  after "$rc"
else
  echo "skipped (--no-eeprom)"
fi

echo
echo "== 3. USB Wi-Fi adapter for Wi-Fi Direct"
# shellcheck disable=SC2016
ssh "$HOST" '
  found=0
  for dev in /sys/class/net/*; do
    [ -e "$dev/phy80211" ] || continue
    name=$(basename "$dev"); case "$name" in p2p-*) continue ;; esac
    bus=$(basename "$(readlink -f "$dev/device/subsystem" 2>/dev/null)")
    [ "$bus" = usb ] || continue
    found=1
    phy=$(basename "$(readlink -f "$dev/phy80211")")
    driver=$(basename "$(readlink -f "$dev/device/driver" 2>/dev/null)")
    if iw phy "$phy" info 2>/dev/null | grep -q "\* P2P-client"; then
      echo "$name ($driver): supports P2P client: good, the bike link will use it (Bluetooth audio stays clean)"
    else
      echo "$name ($driver): NO P2P client support: the bike link will not work on it; use another adapter"
    fi
  done
  [ "$found" = 1 ] || echo "no USB Wi-Fi adapter plugged in: the bike link borrows the onboard radio"
' 2>/dev/null || echo "(Pi not reachable, probably rebooting: run this script again in a minute to check the adapter)"

echo
echo "== 4. clean shutdown on ignition off"
if [ -z "$SHUTDOWN_PIN" ]; then
  echo "skipped (no --shutdown-pin; add it once the ignition-sense supply is wired)"
else
  if [ "$SHUTDOWN_PIN" = off ]; then block=""
  else
    block="dtoverlay=gpio-shutdown,gpio_pin=$SHUTDOWN_PIN,active_low=1,gpio_pull=up"
    [ -n "$POWEROFF_PIN" ] && block+=$'\n'"dtoverlay=gpio-poweroff,gpiopin=$POWEROFF_PIN,active_low=0"
  fi
  # shellcheck disable=SC2029
  ssh "$HOST" "MARK='clean shutdown' BLOCK=$(printf '%q' "$block") CFG=/boot/firmware/config.txt bash -s" \
    < <(remote_config_txt) && rc=0 || rc=$?
  after "$rc"
fi

echo
echo "== 5. battery clock module (DS3231)"
if [ -z "$RTC" ]; then
  echo "skipped (no --rtc)"
else
  if [ "$RTC" = on ]; then block="dtoverlay=i2c-rtc,ds3231"; else block=""; fi
  # The shutdown pin may have been set by an earlier run: it must not be an I2C pin.
  # shellcheck disable=SC2016
  if [ "$RTC" = on ] \
     && ssh "$HOST" 'grep -Eq "^dtoverlay=gpio-(shutdown|poweroff),gpio_?pin=(2|3)(,|$)" /boot/firmware/config.txt'; then
    echo "config.txt uses GPIO 2 or 3 for the clean shutdown: rerun with --shutdown-pin 17 (or another pin) and rewire"
    exit 1
  fi
  ssh "$HOST" "MARK='rtc' BLOCK=$(printf '%q' "$block") CFG=/boot/firmware/config.txt bash -s" \
    < <(remote_config_txt) && rc=0 || rc=$?
  after "$rc"
  # shellcheck disable=SC2029
  ssh "$HOST" "RTC=$RTC bash -s" <<'REMOTE' && rc=0 || rc=$?
set -e
if [ "$RTC" = on ]; then
  # hwclock is in /usr/sbin, outside a plain user's PATH over SSH: ask as root.
  if ! sudo sh -c 'command -v hwclock' >/dev/null; then
    echo "installing hwclock (util-linux-extra)"; sudo apt-get -q update >/dev/null && sudo apt-get -q -y install util-linux-extra >/dev/null
  fi
  sudo systemctl enable tftpush-rtc.service tftpush-rtc-save.timer >/dev/null
  # fake-hwclock restores the last saved time at boot; with a real clock it would only
  # fight it. Disabled, not removed: --rtc off turns it back on.
  if systemctl list-unit-files fake-hwclock.service >/dev/null 2>&1; then
    sudo systemctl disable fake-hwclock.service >/dev/null 2>&1 || true
    echo "fake-hwclock disabled"
  fi
  echo "clock module set up: tftpush-rtc status (after the reboot) shows both clocks"
else
  sudo systemctl disable tftpush-rtc.service tftpush-rtc-save.timer >/dev/null 2>&1 || true
  if systemctl list-unit-files fake-hwclock.service >/dev/null 2>&1; then
    sudo systemctl enable fake-hwclock.service >/dev/null 2>&1 || true
    echo "fake-hwclock enabled again"
  fi
  echo "clock module support removed"
fi
REMOTE
  after "$rc"
fi


if [ "$REBOOT" = 1 ]; then
  echo
  echo "== rebooting the Pi so the new boot settings take effect (about a minute)"
  ssh "$HOST" 'sudo systemctl reboot' || true
fi
