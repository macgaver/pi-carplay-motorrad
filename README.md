**English** | [Français](README.fr.md)

# Pi CarPlay for BMW Motorrad

**Apple CarPlay on the 10.25" screen of your BMW motorcycle, 100% wireless.**

A small Raspberry Pi box and a CarPlay adapter make your bike's navigation screen show
CarPlay: maps, music, messages. You drive it with the handlebar controls. Nothing is wired
to the bike or the phone; you put the box under the seat or in a tank bag.

![The bike's screen, ready to connect your iPhone](docs/screen-wide.jpg)

![How it connects: iPhone, CarPlay adapter, Pi box, bike screen](docs/how-it-connects.svg)

> Hobby project, not affiliated with BMW or Apple. Do the setup with the bike parked, and
> keep your eyes on the road.

**Setup takes about 30 minutes, once.** After that, CarPlay comes up by itself every time
you ride.

---

## Step 1: Buy the parts

| | What | Notes | Example |
| --- | --- | --- | --- |
| 1 | **Raspberry Pi 4 Model B** | 1 GB of memory is plenty | [PiShop.ca](https://www.pishop.ca/product/raspberry-pi-4-model-b-1gb/) |
| 2 | **Carlinkit wireless CarPlay USB adapter, model CPC200-CCPA** | **Only buy one whose listing or box clearly says CPC200-CCPA**: other adapters, even similar-looking ones, won't work. Tested: Carlinkit A15W (shows up as "AutoKit-…") | [Amazon](https://a.co/d/0bSMkhVc) |
| 3 | **microSD card, 32 GB or more** | A fast one (marked A1 or A2): the box starts faster | [Amazon.ca](https://www.amazon.ca/Micro-SD-Cards/b?ie=UTF8&node=3381334011) |
| 4 | **USB battery pack, 10,000 mAh** + a **USB-C cable** | Pick one that gives 3 A (15 W) or more. Tested: over 5 hours of riding | Any good brand |
| 5 | A **case** for the Pi 4 | Optional, but it protects the box | Any Pi 4 case |

> **About the CarPlay adapter (part 2):** many look-alike adapters are sold. The box only
> works with the **Carlinkit CPC200-CCPA**. If the product page or the box doesn't clearly
> say **CPC200-CCPA**, pick another one.

You also need:
- a **BMW Motorrad bike with the 10.25" Connectivity screen and navigation**,
- an **iPhone** with CarPlay,
- a **computer with a microSD card reader**, just once, to prepare the card.

## Step 2: Download the software

Open the **[latest release](https://github.com/macgaver/pi-carplay-motorrad/releases/latest)**
and download the file named **`pi-carplay-motorrad-<version>.img.xz`** (about 900 MB).

Don't unzip it; the next step reads it as it is.

## Step 3: Put the software on the microSD card

1. Install **[Raspberry Pi Imager](https://www.raspberrypi.com/software/)** (free, for
   Windows, macOS and Linux) and put the microSD card in your computer.
2. In Raspberry Pi Imager:
   - **Device**: *Raspberry Pi 4*.
   - **Operating system**: scroll to the bottom, pick **Use custom**, and choose the file
     you downloaded.
   - **Storage**: your microSD card.
3. Click **Next**. If Imager offers to **customise the OS** (user name, Wi-Fi…), say
   **No** / skip it: the card already has everything it needs.
4. Confirm, and wait until Imager says it's done (a few minutes).

## Step 4 (recommended): Add your home Wi-Fi, for automatic updates

With your home Wi-Fi on the card, the box updates itself when a new version comes out (it
asks you first, on the bike's screen). The bike itself doesn't need it.

1. Take the card out and put it back in. A drive called **`bootfs`** appears.
   > On Windows, a message may offer to **format** a disk: click **Cancel**. That is the
   > card's other part, which Windows can't read. Don't format it.
2. Open **`bmw-carplay.txt`** on `bootfs` with Notepad (Windows) or TextEdit (Mac).
3. Fill in these three lines, then save:
   ```
   WIFI_COUNTRY=CA
   WIFI_SSID=The name of your Wi-Fi
   WIFI_PASSWORD=Your Wi-Fi password
   ```
   `WIFI_COUNTRY` is your country's two-letter code: `CA`, `US`, `FR`, `DE`, `GB`, …
4. Eject the card.

### Optional settings page on home Wi-Fi

![Pi CarPlay dashboard with settings, device health and recent errors](docs/home-dashboard.png)

*The screenshot uses sample readings and log messages.*

Before ejecting the card, set `WEB_PASSWORD=` in `bmw-carplay.txt` to a unique password
of 12–128 printable ASCII characters. Add the line if it's missing. Leave it blank to
disable the page. Use a different password from either Wi-Fi network or the Pi login.
Anyone with the card can read this file.

After booting at home, find the Pi's IPv4 address in your router's connected devices.
Open `https://<Pi-IP>/` from the same network and sign in as **pi** with the web password.
The Pi creates its own certificate. Before entering your password, check its SHA-256
fingerprint against the one printed by `sudo tftpush-status` over a trusted SSH connection.
The page is available only on the first Wi-Fi profile. When the bike takes over that radio,
the page closes until home Wi-Fi reconnects.

On a parked bike, connect your phone to the same home Wi-Fi as the Pi. Use the five
tabs to change settings. Switching tabs keeps your edits. Tap the version badge to
open the [GitHub releases](https://github.com/macgaver/pi-carplay-motorrad/releases)
in a new tab. This needs internet access and does not install an update.

To add **Pi CarPlay** to your phone, open **System → Add to Home Screen**.
On iPhone, use Safari’s Share menu, choose **Add to Home Screen** and enable
**Open as Web App** if offered. On Android, use the install button when available
or Chrome’s menu to install or create a shortcut. Some browsers only offer a shortcut
with the Pi’s self-signed certificate. The icon opens the same home Wi-Fi address and
may ask you to sign in again. Reserve the address in your router to keep it stable.
The dashboard needs a live connection and does not cache settings or rides for offline use.

**Save changes** writes to the card and leaves the current session running.
When parked, disconnect the bike and choose **Reboot Pi**, then **Reboot now** to apply
the settings. The dashboard blocks reboots if it detects a bike link, a connected
Bluetooth device or an update in progress. Reload the page when home Wi-Fi reconnects.

**Reboot required** stays visible after a dashboard save, even if you close the
page or reconnect to Wi-Fi. The reminder clears on the next boot. It uses an empty
file in RAM and does not track manual edits to the boot file.

**System → Export settings** downloads the saved CarPlay options, built-in background,
clock and update preferences, frozen-picture timeout and named Wonder Wheel actions
as JSON. Wi-Fi, passwords, Bluetooth settings, location, photos and raw commands
stay on the device. Choose **Import settings**, review the differences and tap
**Apply to form**. Check your settings, then **Save changes** or reload to discard.
Set your own location if you import automatic appearance. Unsupported files are
rejected before changing the form.

Before taking the card out, park and disconnect the bike. Choose **System → Shut down Pi**
and confirm. As with reboot, the dashboard checks Bluetooth, bike Wi-Fi and updates first.
Wait for the Pi to finish shutting down before removing power. Losing the page alone
does not confirm shutdown. Cycle power to start the Pi again.

#### Optional shutdown after a ride

Choose **System → After a ride** or add these lines to `bmw-carplay.txt` on
`bootfs`. Save and reboot. Start with a dry run.

```ini
BIKE_SHUTDOWN=monitor
BIKE_SHUTDOWN_DELAY=15
```

- **Off** (`off`, default) keeps reconnecting as usual.
- **Monitor only** (`monitor`) logs when the Pi would shut down. Check **Ride history**
  for the countdown and decision. The Pi stays on.
- **Shut down Pi** (`auto`) requests a normal system shutdown. Cycle power to restart.
  These two settings stay out of exported backups so importing a file cannot enable shutdown.

The timer runs only after a session has sent a picture and ended. Both the paired TFT’s
Bluetooth connection and bike Wi-Fi must be down within 10 seconds of session cleanup.
Choose a delay of 10, 15, 20, 25 or 30 seconds from the first check with both links down.
A reconnect, failed check or busy updater cancels the action. No timer runs during a ride
or while waiting for the first connection.

**A lost radio connection can look like switching off the ignition, even while riding.**
Test while parked. Measure how long your USB socket stays powered after switching off.
Allow time for the Pi to detect the loss, count down and finish shutting down. The
actual power window varies by bike and socket. If power drops immediately,
software alone cannot finish a clean shutdown.

#### Clock and diagnostics

If the Pi’s clock is wrong, choose **Sync time** while parked and disconnected from the
bike. Compare the two clocks in your browser’s time zone. Check that your phone or computer
has the right date and time before choosing **Sync now**. The Pi uses the browser’s time
at confirmation without a reboot. Its time zone and automatic network time settings stay
unchanged. The usual battery clock save policy still applies.

**Device health** shows the service and restart count, Bluetooth, Carlinkit USB detection,
iPhone and TFT status, network time, CPU temperature, voltage warnings, uptime and build.
The two SD readings show free and total space for the system and boot partitions.
Low space means less than 10% free, capped at a 1 GiB warning threshold. The panel
also flags read-only filesystems and relevant kernel warnings found since boot.
These checks run on demand and cannot predict card failure.

**Power supply** shows **Low voltage** for a recent active warning and **Low earlier**
for a dip detected since boot. The Pi reports warnings rather than a voltage in volts.
Firmware samples refresh every 30 seconds. A short dip may also appear in the kernel log.
The iPhone and TFT readings reflect the last state reported in the current service run.
Missing readings show **Unknown**. Refresh the panel for a new snapshot. It does not
scan for devices or continuously poll the Pi.

**Ride history** reads the existing system journal only when opened or refreshed.
Choose a boot to review connection attempts, first pictures, dongle failures, video
stalls, overheating and power warnings. **Download ride** saves the selected timeline
to your browser. No additional recorder or log files run on the Pi. The dashboard reads
up to 1,500 recent service and kernel warning records and shows up to 60 events per boot
for ten boots. A boot can include multiple rides. Rotation and sudden power loss can
leave gaps. Refresh after the Pi clock syncs to correct the current boot date. Earlier
boot dates are estimates from the journal and may be wrong if the clock was off.

**Boot timings** compares the selected boot with the next older boot in the journal.
Times use the first retained entry for each stage, measured from Linux startup. They
exclude firmware time and stay valid when the clock syncs. The early rows show when
Linux mounted local filesystems, checked the battery clock, started BlueZ and launched
the TFT service. The clock check runs even with `RTC=off`, when it skips probing for
a module. Stages may overlap, so their durations do not add up to total boot time.
The interval between **TFT service launched** and **CarPlay service started** includes
Python startup and application setup. Compare Bluetooth profile
registration with the start of Bluetooth checks to see how long the daemon waited.
The first picture sent to the TFT may be a status screen. Phone and bike connection
times also depend on when those devices become available. Missing stages are omitted
and a dash means the older boot has no matching record. **Download ride** includes
the comparison. After a log rotation, the earliest surviving event may be a retry.

The selected boot shows the last recorded events for the TFT, USB and phone, plus the
last connection warning even after a successful retry. A failed TFT attempt is labelled
with its last observed stage when available. That tells you where to look, but the
journal may be incomplete. **Handlebar inputs** shows the latest 24 received events
before mapping. Look for `WHEEL+` or `UP` to see how your TFT reports a roll.
Press and release count separately. The download includes these events.

**Display → TFT background** changes the status screens while waiting for CarPlay. Pick Neon
sunset, Alpine dawn, Northern lights or Midnight, or choose a JPEG, PNG or WebP file.
Your browser resizes the photo. Save while disconnected from the bike, then reboot.
The Pi keeps one re-encoded JPEG up to 512 KiB in the private dashboard directory.
A reflash clears that photo. Live CarPlay and the separate `IMAGE` setting are unchanged.

**Download report** saves those readings as a text file on your phone or computer.
It excludes settings, device addresses and raw logs. You can refresh **Recent errors**
separately without losing edits.
Network credentials and advanced settings stay in the text file.

## Step 5: Put the box together

1. Slide the microSD card into the slot **under** the Pi.
2. Plug the **CarPlay adapter** into one of the Pi's USB ports (any of the four).
3. Put the Pi in its case.

## Step 6: Power it

**Simple: USB battery pack.** Plug the battery into the Pi's **USB-C** port. The Pi starts as
soon as it gets power. Charge the battery between rides, and unplug the Pi when the bike is
parked, so the battery doesn't run flat.

**Advanced: bike power.** Wired to a 12 V circuit that follows the ignition, through a
**12 V → USB-C adapter (3 A)**, the box starts and stops with the bike. If you're not comfortable with motorcycle wiring, have a shop do it.
If you find a good setup, please share it in the
[Discussions](https://github.com/macgaver/pi-carplay-motorrad/discussions).

Put the box under the seat or in a tank bag. On the **R1300RT**, it fits in the small
compartment under the passenger seat, with this
[3D-printable replacement cover](https://www.thingiverse.com/thing:7439704/files).

## Step 7: Pair the box with the bike (once)

1. Turn the ignition on and power the box. Wait about **one minute** while it starts: the
   green light on the Pi blinks **slowly** when it's ready to pair.
2. On the bike's screen: **Settings > Connections > Mobile device > pair a new device**.
3. Choose **Pi CarPlay**, and confirm the code on the bike. The box confirms its side by
   itself.
4. **Check that it worked:** open the **navigation** on the bike and wait. Within about
   **2 minutes**, the bike's Wi-Fi symbol stops flashing and the screen shows the box's
   **Connect your iPhone** page:

   ![Connect your iPhone screen](docs/screen-wide.jpg)

   The Pi's green light is then **on, with a short blink every 2 seconds**.

**Don't go on to the iPhone until you see this page.** It shows the box and the bike are
fully connected (Bluetooth, then Wi-Fi). If the Wi-Fi symbol keeps flashing or the
navigation stays greyed out after 5 minutes, see
[If something doesn't work](#if-something-doesnt-work) before going further.

**Once it works, lock the pairing.** On home Wi-Fi, open **Device settings → Bluetooth →
Pin a paired TFT**. Select the bike by the last four characters of its Bluetooth address.
Choose **Save changes**, then reboot the Pi when parked. This saves the TFT address and
turns off new pairing. To change bikes, select **No pin**, save and reboot to restore
automatic pairing. Your existing Bluetooth bond stays on the Pi.

The list includes paired BMW and ICC displays and the paired TFT the Pi remembers or
has configured. If you just paired, select the **Bluetooth** tab again to refresh the list.

You can also edit `bmw-carplay.txt` on the card. Set `PAIRING=off`
and `TFT_ADDR=` to your bike's Bluetooth address (on the Pi,
`bluetoothctl devices Paired` shows it). Then no other device can pair with the box, even
right after it starts.

## Step 8: Connect your iPhone (once)

With the **Connect your iPhone** page on the bike's screen:

1. On the iPhone: **Settings > Bluetooth**, and tap the adapter (**AutoKit-…**, the name
   the bike's screen shows).
2. Tap **Use CarPlay** when the iPhone asks.

Keep the iPhone's Wi-Fi and Bluetooth on: wireless CarPlay needs both.

**Done.** From now on, everything connects by itself.

---

## Every ride

1. Turn the ignition on (and power the box if it's on a battery).
2. Open the **navigation** on the bike. CarPlay appears within about a minute.

| Handlebar control | In CarPlay |
| --- | --- |
| Roll up / down | Next / previous item |
| Push left / right | Back / Select |
| Hold left / right | Home / hold Select |

- CarPlay shows on **both** navigation screens, the big wide one and the small square
  box, and follows you when you switch between them.
- CarPlay sound plays through the bike's Bluetooth audio (your helmet headset).

### Customise the handlebar controls

Use **Device settings → Controls** on home Wi-Fi, or edit `bmw-carplay.txt` on
`bootfs` with the Pi switched off. Both use the same `KEYMAP` line. The file
works with the web page disabled. Save your changes and reboot to apply them.

[**Controls**](docs/wonder-wheel.png) shows the six gestures above. **Reverse scrolling** reverses both
input pairs (`WHEEL+` and `WHEEL-`, `UP` and `DOWN`) together. Changing either
roll assigns that direction to both input types. **Separate** means the two
inputs have different assignments in the file. Other edits preserve them.
Check **Ride history → Handlebar inputs** to see what the TFT sends.

To reverse only rotation events, set the active line to

```ini
KEYMAP=WHEEL+=left,WHEEL-=right
```

Some TFTs keep the wheel for volume. If Up and Down move through CarPlay,
use `KEYMAP=UP=left,DOWN=right` instead. The Pi can only remap inputs the TFT sends.

To reverse both pairs and hold Right for Siri, combine the assignments on one line.

```ini
KEYMAP=WHEEL+=left,WHEEL-=right,UP=left,DOWN=right,RIGHT_LONG=siri
```

- Use `UP`, `DOWN`, `LEFT`, `RIGHT`, `OK` and `BACK` for taps. Add `_LONG` for a hold.
  With a custom hold, the tap waits for release. A hold fires on the TFT’s long-press
  signal or on release after 0.8 seconds. A TFT that sends only clicks cannot report holds.
- `left` and `right` move to the previous and next item. `prev` and `next` change media
  tracks. See the boot file for the other actions. Keys mapped to `back` share
  `BACK_LONG` unless you give them their own hold, such as `LEFT_LONG=home`.
- Choose **Reset Wonder Wheel** and **Save changes** to clear just the six gestures.
  To clear all overrides, including separate OK, Back and shared hold actions,
  leave `KEYMAP=` empty.

## Updates

If your home Wi-Fi is on the card (step 4), the box looks for a new version each time it
starts at home. When there is one, the bike's screen asks:

![New version ready: Update now or Not now](docs/screen-update.jpg)

- **UP / DOWN** choose, **RIGHT** confirms.
- **Update now**: keep the ignition on; CarPlay is back in about a minute, on the new
  version.
- **Not now**: CarPlay right away. It asks again next time the box starts at home.

If the bike has never shown the box's screens (for example Navigation stays greyed out),
the question can't appear, so the box installs the new version without asking.

The version number is shown in the corner of the box's screens.

## If something doesn't work

| What you see | What to do |
| --- | --- |
| **"CarPlay dongle not found"** on the bike's screen | The CarPlay adapter isn't plugged in, or is still starting. Check it's in a USB port on the Pi and wait a minute. |
| After pairing, the bike's **Wi-Fi symbol keeps flashing** and the navigation stays greyed out | The bike paired over Bluetooth, but the box can't join the bike's Wi-Fi. Check: it's a **Raspberry Pi 4 Model B**; the bike has the **10.25" screen**; `WIFI_COUNTRY` (step 4) is your country; the battery gives 3 A. Away from your home Wi-Fi, switch everything off, power the box, wait a minute, then turn the ignition on and wait 5 minutes. Still flashing? Ask in the [Discussions](https://github.com/macgaver/pi-carplay-motorrad/discussions), saying what the green light does. |
| The bike doesn't list **Pi CarPlay** | The box needs about a minute after power-up. Check its green light blinks slowly. |
| Pairing a **different bike** | Switch the box off and on, and pair the new bike within 3 minutes. Only your bike can pair outside of that. |
| The iPhone doesn't connect | Turn the iPhone's Wi-Fi and Bluetooth on. If it still won't, forget the AutoKit in the iPhone's Bluetooth settings and do step 8 again. |
| The box's screen flashes, then the bike reconnects | Normal: the box fixes a stuck connection by itself, usually within 30 seconds. |
| **"CarPlay picture frozen"** on the bike's screen | CarPlay sent no new picture for a minute (`CARPLAY_STALE`). The box asks the adapter again by itself, and the map comes back as soon as the iPhone sends it. If it shows while you're stopped at a light on a still screen, raise `CARPLAY_STALE`. Often: the iPhone is locked up or out of battery. |
| The picture gets choppy on hot days, or the box restarts by itself | Read the health log on the Pi: `journalctl -u tftpush \| grep thermal`, or `tftpush-status`. "Pi is hot" means it needs air or a heatsink; "under-voltage" means the battery or 12 V converter is too weak (3 A or more). |
| Text too small in CarPlay | On the iPhone: turn Display Zoom off and choose a larger text size for CarPlay in the Accessibility settings. |

![CarPlay dongle not found screen](docs/screen-no-dongle.jpg)

**Green light on the Pi:**

| Light | Meaning |
| --- | --- |
| Slow blink | Waiting to be paired with the bike |
| Fast blink | Connecting to the bike |
| On, short blink every 2 s | Connected to the bike, waiting for the iPhone |
| Steady on | CarPlay on the bike's screen |

## Settings (optional)

`bmw-carplay.txt` on the card (step 4) holds the settings, read each time the box starts.
Change a line, or add it if it isn't there. The most useful ones:

| Setting | Values | What it does |
| --- | --- | --- |
| `ZOOM` | `small`, `normal`, `large` | Size of CarPlay in the small square nav box |
| `SMALL_NAV_VIEW` | `center`, `left`, `right` | Which part of the map the square box shows |
| `CARPLAY_NIGHT` | `0`, `1`, `auto` | CarPlay dark mode; `auto`: dark after sunset, light after sunrise (needs `LOCATION`) |
| `LOCATION` | `latitude,longitude` | Where you ride, for `CARPLAY_NIGHT=auto`, e.g. `49.28,-123.12`. Two decimals is plenty |
| `KEYMAP` | e.g. `WHEEL+=left,WHEEL-=right` | [Handlebar controls](#customise-the-handlebar-controls). Empty restores defaults. |
| `BT_NAME` | any name | The name the bike shows when pairing |
| `PAIRING` | `auto`, `always`, `off` | When the box accepts a new pairing (`off` once your bike is paired) |
| `TFT_ADDR` | Bluetooth address | Your bike's screen; empty: learnt from the first pairing |
| `CARPLAY_STALE` | seconds, `0` | How long without a new picture before the "CarPlay picture frozen" screen (default `60`; `0`: never) |
| `BIKE_SHUTDOWN` | `off`, `monitor`, `auto` | [Optional shutdown after a ride](#optional-shutdown-after-a-ride). Defaults to off. |
| `BIKE_SHUTDOWN_DELAY` | `10`, `15`, `20`, `25`, `30` | Seconds with both bike links down. Defaults to 15. |
| `AUTO_UPDATE` | `on`, `any`, `off` | Updates on the home Wi-Fi (`any`: also on a phone hotspot; `off`: never) |

## Optional extras

Each one is set up from a computer with this repository, with `tools/setup-pi.sh`; the top
of the script explains every option. It needs SSH access to the box: before its first
start, add your computer's public key under `ssh_authorized_keys:` in `user-data` on the
card (see [image/README.md](image/README.md)). Without options it installs the code from
the repository, sets the faster boot order and checks the USB Wi-Fi adapter:

```sh
tools/setup-pi.sh pi@bmw-carplay.local
```

**USB Wi-Fi adapter.** The Pi's own Wi-Fi shares its radio with Bluetooth, which can make
the helmet audio choppy. A USB adapter takes over the link to the bike, but it must support
Wi-Fi Direct as a client: on Linux, `iw list` must show `* P2P-client` under "Supported
interface modes". Many cheap adapters don't. Tested and **not** working: CanaKit "WLAN 11n"
(RTL8188CUS), D-Link DWA-182 rev C (RTL8812AU). Adapters with a MediaTek MT7612U chip (for
example the ALFA AWUS036ACM) support it. Plug it into a **black** USB 2.0 port: the blue USB 3
ports disturb 2.4 GHz radios. `setup-pi.sh` tells you whether the adapter will work.

**Battery clock module (DS3231).** The Pi has no clock of its own: away from your home Wi-Fi
it runs on the last saved time, so automatic night mode switches at the wrong time. A DS3231
module keeps the time. Wire it to the Pi's header: VCC to pin 1 (**3.3 V**, not 5 V), SDA to
pin 3, SCL to pin 5, GND to pin 9, with the Pi switched off. That's all: the Pi finds the
module at the next power-up and uses it from then on (`RTC=off` in `bmw-carplay.txt` turns
this off). A new module gets the time from the Pi within 15 minutes of a start-up at home.
`tftpush-status` on the Pi shows both clocks.

> **Check the module's battery.** Many cheap DS3231 boards (often marked ZS-042) charge
> their coin cell, but ship with a non-rechargeable CR2032, which can swell or leak, more so
> in the heat under a seat. Use a rechargeable **LIR2032**, or remove the board's charging
> resistor or diode.

## Help and ideas

Questions, ideas, a good way to power the box from the bike? Share them in the
[Discussions](https://github.com/macgaver/pi-carplay-motorrad/discussions).

Developers: how it works, the code, and building the software yourself are in
[docs/DEVELOPERS.md](docs/DEVELOPERS.md).

MIT license, see [LICENSE](LICENSE).
