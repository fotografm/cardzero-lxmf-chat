# cardzero — Reticulum LoRa chat on the M5Stack CardputerZero

Turns an **M5Stack CardputerZero** with the **Cap LoRa-1262** into a stand-alone
[Reticulum](https://reticulum.network) / LXMF chat node:

- **rnsd** drives the cap's bare **SX1262** radio directly over SPI (no RNode
  firmware, no USB radio) and talks to normal RNodes on the same LoRa settings.
- **rns-web** — a small LXMF chat service with a browser page (`:8082`):
  node list from announces, chats, and a **Ping** button (link round trip,
  hops, RSSI/SNR).
- **LXMF Chat** — the same chat on the Cardputer's own 320×170 screen and
  keyboard, started from the M5 launcher like any other app.

Both front ends use the same backend, so the browser and the LCD always show
the same nodes and messages.

```
            Cap LoRa-1262 (SX1262, SPI)
                     │
   rnsd + SX126xInterface.py  (Reticulum shared instance)
                     │
               rns-web.py  ── :8082 chat page (browser on the LAN)
                     │       └ :8083 WebSocket
                     │
               cz-chat.py  ── LCD + keyboard ("LXMF Chat" in the launcher)
```

Tested on 2026-12-01: CardputerZero (C154, stock M5Stack image, Debian 13
"trixie" arm64, kernel 6.18), Cap LoRa-1262, two-way chat and pings with an RNode
(RAK4631) at 869.463 MHz / 125 kHz / SF8 / CR 4/5.

---

## Contents

1. [Hardware](#1-hardware)
2. [Install](#2-install)
3. [Optional tweaks](#3-optional-tweaks)
4. [Using it](#4-using-it)
5. [Configuration](#5-configuration)
6. [How the hardware is driven](#6-how-the-hardware-is-driven)
7. [Files installed](#7-files-installed)
8. [Troubleshooting and lessons learned](#8-troubleshooting-and-lessons-learned)
9. [Uninstall](#9-uninstall)
10. [Credits and licences](#10-credits-and-licences)

---

## 1. Hardware

- **M5Stack CardputerZero** (Raspberry Pi Compute Module 0: 4× Cortex-A53
  1 GHz, 512 MB RAM, microSD), running the **stock M5Stack image**. The image
  provides the drivers this project relies on: LCD, keyboard, the IO expander
  that switches the cap's 5 V, and the M5 launcher.
- **Cap LoRa-1262** (SX1262, 868–923 MHz, with GPS) on the top EXT connector.
- **A LoRa antenna on the cap before anything transmits.** Transmitting
  without an antenna can damage the radio.

Power the Cardputer **off** before fitting or removing the cap (no hot-swap).

**The power slider is safe to use on its own.** Sliding it left is not a hard
cut: M5Stack's kernel module `powerfail_suo` watches the switch (GPIO6,
`SW_DET`). It turns the backlight off, then uses the SysRq keys **S** (sync all
data to the SD card), **U** (remount filesystems read-only) and **O** (power
off). The SD card can't be corrupted that way. It is an emergency stop rather
than a full shutdown, though: running programs aren't stopped first, so rnsd
doesn't save its list of known nodes and paths (it relearns them from
announces). For a fully clean stop run `sudo poweroff`, then slide left.
Chat messages are safe either way: rns-web writes each one to its database at once.

## 2. Install

You need: the Cardputer on your network (Wi-Fi, or Ethernet with the USB switch
on the left side set to **Host**), SSH access as the normal user, and a
LoRa antenna fitted.

**1. Copy this repository to the Cardputer.** From a computer with the repo:

```sh
tar czf cardzero.tgz cardzero
scp cardzero.tgz user@<cardputer-ip>:
```

or, on the Cardputer, download a release tarball, e.g.

```sh
wget -O cardzero.tgz https://github.com/fotografm/cardzero-lxmf-chat/archive/refs/heads/main.tar.gz
```

**2. Unpack and run the installer on the Cardputer:**

```sh
mkdir -p ~/cardzero-src
tar xzf cardzero.tgz -C ~/cardzero-src --strip-components=1
cd ~/cardzero-src
./install.sh                      # or: ./install.sh --name my-node
```

The installer:

1. checks it is on a CardputerZero (CM0) with SPI enabled and the stock image;
2. makes sure the Debian packages are present: `i2c-tools`, `python3-venv`,
   `python3-libgpiod`, `python3-spidev`, `python3-pil`, `python3-numpy`,
   `python3-evdev` and `fonts-dejavu-core`. On the M5Stack image all of them
   except perhaps `i2c-tools` are already installed;
3. creates the Python venv `~/rns-venv` (with `--system-site-packages`) and
   installs the pinned packages from `requirements.txt`: rns, lxmf, websockets
   and msgpack from PyPI, and LoRaRF from GitHub;
4. installs `SX126xInterface.py` into `~/.reticulum/interfaces/` and the
   Reticulum config into `~/.reticulum/config`. **An existing config is never
   overwritten**: if it has no SX126x section, the cardzero version is saved as
   `config.cardzero` for you to merge;
5. installs the cap power service, the systemd units `cardzero-cap`, `rnsd`
   and `rns-web`, and a sudoers rule (`/etc/sudoers.d/cardzero-rns-web`,
   checked with `visudo`) that lets your user run exactly
   `systemctl start --no-block rns-web.service` and
   `systemctl stop rns-web.service` without a password;
6. installs rns-web in `~/rns-web/` with your display name;
7. installs the LCD app (`~/cardzero-lcd/`, `/usr/local/bin/cz-chat`, a launcher
   entry and an icon) and restarts the M5 launcher so "LXMF Chat" appears;
8. by default enables **nothing** at boot (see "LXMF Chat owns the radio"
   below) and leaves the stack stopped; with `--web-at-boot` it enables and
   starts `cardzero-cap`, `rnsd` and `rns-web` and prints the radio status.

Running it again is safe. Program files are replaced, but configs, identities
and messages are kept. Options: `--name NAME` sets the LXMF display name
(default `cardputer`); `--no-lcd` installs the web page only (and implies
`--web-at-boot`); `--web-at-boot` runs the whole stack from boot.

**LXMF Chat owns the radio (default).** Nothing Reticulum-related runs at
boot: the cap's 5 V is off and the SX1262 and its GPIO lines are free, as on a
stock CardputerZero.
- **Open LXMF Chat:** it can't reach rns-web, so it runs the allowed `sudo`
  command `systemctl start --no-block rns-web.service`. rns-web `Requires=`
  rnsd, which `Requires=` cardzero-cap, so systemd powers the cap, starts rnsd
  and then rns-web. The app shows "Starting Reticulum (radio goes live)…" and
  connects after 15–25 s. rns-web announces you ~5 s after it starts and then
  every 15 minutes; you are reachable (receipts, pings, path replies).
- **Quit LXMF Chat (Esc twice):** it runs `systemctl stop rns-web.service
  rnsd.service cardzero-cap.service` and shows "Radio off - LoRa cap free".
  Nothing transmits any more (checked: no answer to a ping from another node,
  TX counter unchanged), the cap is unpowered, and the radio is free for other
  apps.
- **M5's own LoRa and GPS apps** use the same SX1262 and cap. They work when
  LXMF Chat is closed; **don't run them while LXMF Chat is open** (they and
  rnsd fight over the radio's GPIO lines: "Device or resource busy"). The
  built-in LoRa app needs **v1.0.4 or newer** (see Troubleshooting).
- The web page on :8082 only exists while LXMF Chat has Reticulum running.
- **Don't run `rnstatus` (or any RNS tool) while rnsd is stopped:** with no
  rnsd it becomes the shared instance itself and opens the radio. Use
  `systemctl is-active rnsd` instead.

**3. Check:**

```sh
systemctl is-active cardzero-cap rnsd rns-web   # all inactive until LXMF Chat runs
```

Open **LXMF Chat**, then (while it runs) `~/rns-venv/bin/rnstatus` shows
`SX126xInterface[Cap LoRa-1262] Status: Up`, and the chat page is at
`http://<cardputer-ip>:8082`. Other nodes appear as their
announces arrive, typically within 15–60 minutes. Press **Announce Now** so
others see you straight away.

## 3. Optional tweaks

`./tweaks.sh slim | hdmi-desktop | silence | screen-on | all`

| Tweak | What it does | Why |
|---|---|---|
| `slim` | GPU memory 128 → 64 MB; boot to text mode (no Raspberry Pi desktop); cancels the Raspberry Pi first-boot "enter new username" dialog. **Reboot afterwards.** | With the stock desktop, only about 126 MB is free and swap is in use. After `slim`, about 200 MB is free with no swap, even with everything running. The M5 launcher is a separate service and keeps working. |
| `hdmi-desktop` | Installs `cardzero-hdmi-desktop.service`. At boot it checks `/sys/class/drm/card*-HDMI-A-*/status`: with a monitor **connected** it starts the Raspberry Pi desktop (lightdm) on HDMI; without one the device stays in `slim`'s text mode. Use together with `slim`. | HDMI works when you want it, without paying ~70 MB of RAM the rest of the time. Checked **at boot only**: plug the monitor in and switch it on before powering up. |
| `silence` | Replaces the launcher's 17 UI sounds (keys, startup, shutdown, …) with silence, using `dpkg-divert` so updates keep them silent | No beeping; music and other apps' audio are unchanged |
| `screen-on` | Sets the launcher's "Dark time" to never (`"dark_time": 0` in `~/.config/cardputerzero/config.json`) | The LCD stays on |

Camera apps may need more than 64 MB of GPU memory. Undo instructions are in
[Uninstall](#9-uninstall).

**HDMI with `slim`:** in text mode nothing draws to HDMI. The stock image also
turns the text console off on all screens (`fbcon=map:off`), so a connected
monitor stays black. Options: `hdmi-desktop` (desktop at boot when a monitor
is connected), `sudo systemctl start lightdm` (desktop until the next reboot,
needs a USB keyboard/mouse or Desk Mode), or the M5 store app **Desk Mode**
(starts the desktop on plug-in and lets the built-in keyboard type on it).
Measured: text mode about 185–200 MB free and no swap; with the desktop about
95–135 MB free and 140+ MB in swap.

## 4. Using it

### Browser — `http://<cardputer-ip>:8082`

Node list (from announces) on top, chat underneath. Select a node to chat with
it. **📶 Ping** opens a link to the selected node and shows the round trip, hops,
interface, relay and the signal of the reply as your radio heard it. **Announce
Now** announces this node. The page reloads itself when rns-web restarts.

### LCD — "LXMF Chat" in the launcher menu

Opening it starts Reticulum (cap power, rnsd, rns-web) and quitting it
(Esc twice) stops all three: see "LXMF Chat owns the radio" in section 2.

| Screen | Keys |
|---|---|
| **Nodes** | **F** up, **X** down (also **Fn+F / Fn+X**), **Enter** open chat, **P** or **Tab** ping, **A** announce, **Esc twice** (within 2 s) quit + stop Reticulum (radio off, cap free) |
| **Chat** | type, **Enter** send, **Backspace** delete, **Tab** ping, **Fn+F / Fn+X** scroll, **Esc** back to the node list |
| **Ping** | **Enter** ping again, **Esc** close |

Symbols: **Sym + key** gives what is printed on the key, e.g. Sym + N = `/`.
All 32 printed symbols are mapped. **Shift** gives capitals and the US shifted
digit symbols.

Nodes with unread messages are marked with a yellow ●, and a new message pops up
a short notice on any screen. Hops show as `1hop`, `2hop`, …; the age column is
the time since the node was last heard. Announces, messages and ping results redraw the
screen at once; the clock and ages also refresh every 5 s (`TICK` in
`cz-chat.py`; one redraw costs about 50 ms CPU, so ~1 % of a core).

> When the app is updated, a copy that is already open keeps running the old
> code until you leave it with **Esc** and open it again.

## 5. Configuration

**Radio:** `~/.reticulum/config`, section `[[Cap LoRa-1262]]`, then
`sudo systemctl restart rnsd`:

```ini
  [[Cap LoRa-1262]]
    type = SX126xInterface
    interface_enabled = True
    frequency = 869463000        # Hz
    bandwidth = 125000           # Hz
    spreadingfactor = 8
    codingrate = 5               # 4/5
    txpower = 20                 # dBm (SX1262 max 22)
    sync_word = 0x12             # RNode / Reticulum default
    spi_bus = 0
    spi_cs = 1                   # /dev/spidev0.1
    gpio_chip = 0
    pin_cs = -1                  # -1 = the kernel drives chip select (see section 6)
    pin_irq = 23                 # DIO1
    pin_busy = 22
    pin_reset = 26
    pin_txen = -1                # antenna switch is on an IO expander, not a GPIO
    pin_rxen = -1
    dio3_tcxo_voltage = 1.8
```

The frequency, bandwidth, spreading factor, coding rate and sync word must match
the other nodes you want to reach. Keep `txpower` and duty cycle within your
local regulations.

**Transport:** `enable_transport = False` in `[reticulum]` by default, so this
node does not relay for others. A neighbouring node with transport on lets the
Cardputer reach nodes it can't hear directly.

**Display name:** re-run `./install.sh --name NEWNAME`, or edit `DISPLAY_NAME` in
`~/rns-web/rns-web.py` and `sudo systemctl restart rns-web`.

**Ports:** rns-web listens on all interfaces: 8082 for the page and 8083 for the
WebSocket. There is no login, so use it on a trusted LAN only.

## 6. How the hardware is driven

All of this was confirmed on the device (2026-12-01).

**Wiring.** The Cap's 14-pin bus lines up one-to-one with the CardputerZero's
EXT 2.54-14P connector:

| Cap signal | EXT pin | CM0 GPIO / device |
|---|---|---|
| LoRa RST | 1 (HAT_P0) | GPIO26 |
| LoRa IRQ (DIO1) | 3 (HAT_P1) | GPIO23 |
| LoRa BUSY | 5 | GPIO22 |
| LoRa SCK / MOSI / MISO | 7 / 9 / 11 | GPIO11 / 10 / 9 (SPI0) |
| LoRa NSS | 13 | GPIO7 = SPI0 CE1 → `/dev/spidev0.1` |
| SDA / SCL | 8 / 10 | GPIO2 / 3 (I²C bus 1) |
| GPS RX / TX | 12 / 14 | GPIO14 / 15 → `/dev/serial0`, 115200 baud, NMEA |

The LCD uses SPI0 CE0 (`spi0.0`), so the radio has CE1 to itself. HAT_P0/P1 can
be switched in software to a USB port. They must stay GPIO, which is the default.

**Cap power.** The cap's 5 V is switched off at boot. It is controlled by
`/sys/class/leds/ext_5v_out/brightness` (1 = on).

**Antenna switch.** It is on a PI4IOE5V6408 IO expander at I²C address **0x43**
(ID register 0x01 reads 0xA2), and is enabled by setting pin P0 high:

```sh
i2cset -y 1 0x43 0x03 0x01   # P0 = output
i2cset -y 1 0x43 0x07 0xFE   # P0 not high-impedance
i2cset -y 1 0x43 0x05 0x01   # P0 high = antenna switch on
```

`cardzero-cap.service` runs `cardzero-cap-on`, which does both steps before rnsd
starts.

**TCXO.** The SX1262 reports a crystal start error (0x20) after reset until
DIO3 powers its TCXO. **1.8 V** clears it, hence `dio3_tcxo_voltage = 1.8`.

**Chip select.** The LoRaRF driver normally toggles chip select itself as a
GPIO, but GPIO7 belongs to the kernel's SPI driver. Our one-line change
(`reticulum/SX126xInterface-cardzero.patch`) makes `pin_cs = -1` mean "the kernel
frames each transfer". Every LoRaRF command is a single SPI transfer, so this is
safe. Re-apply the patch if you update `SX126xInterface.py` from upstream.

**Preamble.** The interface sends an 8-symbol preamble while RNodes use 18 or
more. In testing the RNode decoded it without problems.

**LCD app.** It draws with PIL, converts to RGB565 with numpy and writes to
`/dev/fb_lcd` (320×170, 16-bit). The LCD's framebuffer number is not fixed: with
an HDMI monitor at boot the HDMI driver takes `/dev/fb0` and the LCD becomes
`/dev/fb1`. M5's udev rule keeps `/dev/fb_lcd` pointing at the LCD (the launcher
uses it too); the app falls back to `/dev/fb0` only if the link is missing. It reads the keyboard from
`/dev/input/by-path/platform-3f804000.i2c-event` with evdev, grabbing it while
running so the launcher ignores the keys.

**Keyboard codes.** Fn sends code 389 and Sym sends code 383. Fn+F/X send real
UP/DOWN codes. The Sym layer sends non-standard codes (`KP1`, `HENKAN`, …),
which are translated with a table derived from Desk Mode (see credits).

## 7. Files installed

| Path | From |
|---|---|
| `~/rns-venv/` | Python venv: `requirements.txt` |
| `~/.reticulum/config` | `reticulum/config` (only if no config exists) |
| `~/.reticulum/interfaces/SX126xInterface.py` | `reticulum/SX126xInterface.py` (upstream + cardzero patch) |
| `/usr/local/bin/cardzero-cap-on` | `bin/cardzero-cap-on` |
| `/usr/local/bin/cardzero-hdmi-desktop`, `/etc/systemd/system/cardzero-hdmi-desktop.service` | `bin/`, `systemd/` (only with `tweaks.sh hdmi-desktop`) |
| `/etc/systemd/system/cardzero-cap.service`, `rnsd.service`, `rns-web.service` | `systemd/` (`@USER@` and `@HOME@` filled in) |
| `/etc/sudoers.d/cardzero-rns-web` | `sudoers/cardzero-rns-web` (`@USER@` filled in, mode 440) |
| `~/rns-web/rns-web.py`, `rns-index.html`, `textsize.js` | `rns-web/` |
| `~/cardzero-lcd/cz-chat.py`, `/usr/local/bin/cz-chat` | `lcd/` |
| `/usr/share/APPLaunch/applications/cz-chat.desktop`, `/usr/share/APPLaunch/share/images/cz-chat.png` | `lcd/` |

Created at run time and never touched by the installer: `~/.reticulum/storage/`
(the Reticulum identity), `~/rns-web/lxmf-storage/identity` (your LXMF address),
`~/rns-web/messages.db` (chat history).

`tools/` contains helpers that are not installed:
- `cardzero-test.py`: announce as a test LXMF identity and link-ping a peer
  (`cardzero-test.py <peer lxmf hash> [pings] [stay_s]`).
- `cz-termtest.py` and `.desktop`: probe the launcher's built-in terminal
  (45×10, vt100, no colours, which is why the LCD app draws directly instead).

## 8. Troubleshooting and lessons learned

| Symptom | Cause and fix |
|---|---|
| `SX126xInterface … not detected` / no RX | Cap not powered or antenna switch off: `systemctl status cardzero-cap`. Check `cat /sys/class/leds/ext_5v_out/brightness` = 1 and `i2cget -y 1 0x43 0x05` = 0x01. Power off before fitting the cap. |
| Radio starts but never transmits or receives | TCXO voltage. Keep `dio3_tcxo_voltage = 1.8`. |
| `Device or resource busy` on GPIO7 | `pin_cs` must be `-1`. The kernel owns GPIO7 as SPI CE1 (patched interface). |
| M5's LoRa app sends nothing, says "PI4IO write fail" / "POL write fail" | Two causes: (1) LXMF Chat (rnsd) was holding the radio — quit LXMF Chat first; (2) the image's built-in LoRa app **1.0.1** fails to set up the cap's antenna-switch chip. Install M5's **v1.0.4** from github.com/CardputerZero/Cap-LoRa-1262/releases (`sudo apt install ./m5cardputerzero-cap-lora-1262_1.0.4_m5stack1_arm64.deb`), then pick region EU_868 (869.525 MHz, 125 kHz, SF12, sync 0x34 — not compatible with Reticulum). |
| LXMF Chat says "Can't start rns-web (sudo rule missing?)" | `/etc/sudoers.d/cardzero-rns-web` is missing or doesn't match: re-run `./install.sh`. Check with `sudo -n -l /usr/bin/systemctl start --no-block rns-web.service`. |
| Web page :8082 not reachable | Reticulum only runs while LXMF Chat is open (default). Open the app, or install with `--web-at-boot`. |
| rnsd running but the radio never opens | Another RNS program grabbed the shared instance while rnsd was starting. The rnsd unit now checks that it owns `@rns/default` and restarts otherwise. rns-web waits for rnsd. |
| Other nodes shown by hash, or by a number (e.g. "68"), instead of their name | Announce names come in two formats: LXMF sends a msgpack list (LXMF ≥ 1.3 adds trailing data); NomadNet nodes and old LXMF send plain text. rns-web reads msgpack only when the first byte is a list marker (0x90–0x9f) and then only the first object; everything else is text. Before this fix, Ding's NomadNet node "Ding loramesh.org delivery stats" appeared as "68" ("D" = 0x44 = msgpack integer 68). Propagation nodes announce `[enabled, timebase, ..., {1: name}]`: the name is in the metadata map under integer key 1, and msgpack refuses integer map keys unless `strict_map_key=False` (otherwise the raw bytes were shown, e.g. garbage before "Ding loramesh.org propagation"). Conversations whose sender wasn't in the announce list when a message arrived (e.g. right after an rns-web restart) take the name from Reticulum's stored announce data (`known_name()`); message times stay the sender's own, so a node with a wrong clock shows up as such. |
| Ping says "unknown destination type" | MeshChat nodes also announce a `call.audio` destination under the same name. rns-web now lists only chat-capable destinations, prefers the LXMF address, and Ping falls back to the node's LXMF address. |
| Ping to a node fails, then works via a relay | Usually the far node not hearing you (weak uplink, collisions, or it is transmitting at that moment). Try again. A path via a better-placed transport node often works. |
| Boot hangs in text mode / cloud-init stays running | The Raspberry Pi first-boot "new username" dialog waits on a hidden console. `sudo cancel-rename <user>` (part of `tweaks.sh slim`). This also removes the "SSH may not work…" login notice. |
| Little free RAM, swap in use | The desktop is running. Use `tweaks.sh slim` and reboot (with `hdmi-desktop`, boot without a monitor). |
| HDMI monitor stays black | Text mode (`slim`) has no desktop and the console is off on all screens (`fbcon=map:off`). Use `tweaks.sh hdmi-desktop` and boot with the monitor on, or `sudo systemctl start lightdm`. `cat /sys/class/drm/card0-HDMI-A-1/status` must say `connected`; a monitor that is off or asleep can read `disconnected`. |
| An M5 app (e.g. the LoRa-1262 GPS app) seems stuck on "loading" after booting with HDMI | It draws to a hard-coded `/dev/fb0`, which is the HDMI screen after an HDMI boot. Press Esc to leave it, and boot without HDMI to use it. (LXMF Chat uses `/dev/fb_lcd` and is not affected.) |
| LCD app shows old behaviour after an update | Leave it with Esc and open it again. Or `pkill -f cz-chat.py`, and the launcher comes back. |
| LCD keys don't do what you expect | Every key event is logged to `/tmp/cz-chat-keys.log`. Errors go to `/tmp/cz-chat.err`. |
| `sudo -v` asks for a password although sudo is passwordless | `sudo -v` needs *every* sudo rule to be NOPASSWD. The installer uses `sudo true`. |
| `locale.Error` when running a Python tool over SSH | Your SSH client passes a locale the device doesn't have (e.g. `en_US.UTF-8`). Use `LANG=C.UTF-8`. |

Other notes:
- **Cloned SD cards** are identical, including the Reticulum and LXMF
  identities. Never run two copies at the same time.
- **Screen timeout** is `"dark_time"` (seconds, 0 = never) in
  `~/.config/cardputerzero/config.json`.
- The M5 launcher is a systemd **user** service (`APPLaunch.service`), and the
  user has lingering enabled, so it runs without the desktop. Launcher entries
  are `.desktop` files in `/usr/share/APPLaunch/applications/`. After adding one,
  run `systemctl --user restart APPLaunch`.
- The UI sounds are played from `/usr/share/APPLaunch/share/audio/`. There is no
  setting file for them, hence the `dpkg-divert` approach.

## 9. Uninstall

```sh
sudo systemctl disable --now rns-web rnsd cardzero-cap
sudo rm /etc/systemd/system/{rns-web,rnsd,cardzero-cap}.service /usr/local/bin/{cardzero-cap-on,cz-chat} /etc/sudoers.d/cardzero-rns-web
sudo rm /usr/share/APPLaunch/applications/cz-chat.desktop /usr/share/APPLaunch/share/images/cz-chat.png
sudo systemctl daemon-reload; systemctl --user restart APPLaunch
rm -rf ~/rns-venv ~/cardzero-lcd ~/.reticulum/interfaces/SX126xInterface.py
# ~/rns-web (identity + messages) and ~/.reticulum (identity + config): delete only if you no longer need them
```

Undo the tweaks:
- **slim:** `sudo systemctl set-default graphical.target`, and restore
  `/boot/firmware/config.txt.bak-cardzero-slim` (or set `gpu_mem=128`). Then reboot.
- **silence:** for each silenced file `F` in `/usr/share/APPLaunch/share/audio/`, run
  `sudo rm F && sudo dpkg-divert --rename --remove F`. Then
  `systemctl --user restart APPLaunch`.
- **hdmi-desktop:** `sudo systemctl disable cardzero-hdmi-desktop`.
- **screen-on:** choose a Dark time in the launcher's Settings.

## 10. Credits and licences

- This repository: MIT (see `LICENSE`).
- `reticulum/SX126xInterface.py`: from
  [reticulum-meshadv-mod](https://github.com/warrenjmcdonald/reticulum-meshadv-mod)
  (MIT, Andrew-a-g / warrenjmcdonald), plus the cardzero chip-select patch.
- [LoRaRF-Python](https://github.com/warrenjmcdonald/LoRaRF-Python): SX126x driver
  (MIT, chandrawi, fork by warrenjmcdonald). Installed by pip, not included here.
- [Reticulum](https://github.com/markqvist/Reticulum) and
  [LXMF](https://github.com/markqvist/LXMF) by Mark Qvist (Reticulum License).
  Installed by pip, not included here.
- The Sym-key translation table in `lcd/cz-chat.py` is derived from
  [cz-desk-mode](https://github.com/InstantComet/cz-desk-mode) (MIT, InstantComet).
- rns-web descends from lxmf-webchat-app (MIT).
