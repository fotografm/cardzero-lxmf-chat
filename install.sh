#!/bin/bash
# cardzero installer — Reticulum + LXMF chat on an M5Stack CardputerZero
# with the Cap LoRa-1262 (bare SX1262 on SPI).
#
# Run ON THE CARDPUTER, as your normal user (it uses sudo), from the unpacked repo:
#     ./install.sh [--name NAME] [--no-lcd] [--web-at-boot]
#
#   --name NAME   LXMF display name shown to other nodes (default: cardputer)
#   --no-lcd      skip the LCD chat app (web page only; implies --web-at-boot)
#   --web-at-boot start cardzero-cap, rnsd and rns-web at boot. Default: nothing
#                 starts at boot; opening the LCD app 'LXMF Chat' starts them and
#                 quitting it stops them (radio silent, LoRa cap free for M5's apps).
#
# Safe to run again: it re-installs the program files, but never overwrites an
# existing ~/.reticulum/config, Reticulum identity, LXMF identity or message DB.
# Optional device tweaks (RAM, sounds, screen timeout) are in ./tweaks.sh.
set -euo pipefail
cd "$(dirname "$0")"

NAME="cardputer"
LCD=1
WEB_BOOT=0
while [ $# -gt 0 ]; do
    case "$1" in
        --name)   NAME="${2:-}"; shift 2 ;;
        --no-lcd) LCD=0; WEB_BOOT=1; shift ;;
        --web-at-boot) WEB_BOOT=1; shift ;;
        -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
        *) echo "Unknown option: $1 (see --help)"; exit 1 ;;
    esac
done
[[ "$NAME" =~ ^[A-Za-z0-9_.-]{1,32}$ ]] || { echo "--name: use 1-32 of A-Z a-z 0-9 _ . -"; exit 1; }

U=$(id -un)
H=$HOME
VENV="$H/rns-venv"
say()  { printf '\n\033[1;32m== %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!! %s\033[0m\n' "$*"; }
render() {  # render a template (@USER@, @HOME@) and install it with sudo
    local src=$1 dst=$2 mode=$3 tmp
    tmp=$(mktemp)
    sed "s|@USER@|$U|g; s|@HOME@|$H|g" "$src" > "$tmp"
    sudo install -m "$mode" "$tmp" "$dst"
    rm -f "$tmp"
}

# ── checks ────────────────────────────────────────────────────────────────────
[ "$(id -u)" -ne 0 ] || { echo "Run as your normal user (the script uses sudo), not as root."; exit 1; }
grep -qa "Compute Module 0" /proc/device-tree/model 2>/dev/null \
    || { echo "This does not look like a CardputerZero (Raspberry Pi CM0). Aborting."; exit 1; }
sudo true   # (not sudo -v: that asks for a password unless every sudo rule is NOPASSWD)
[ -e /dev/spidev0.1 ] || { echo "/dev/spidev0.1 is missing: dtparam=spi=on must be in /boot/firmware/config.txt"; exit 1; }
[ -e /sys/class/leds/ext_5v_out/brightness ] \
    || { echo "ext_5v_out switch missing: is this the stock M5Stack CardputerZero image?"; exit 1; }
for g in gpio i2c spi video input; do
    id -nG "$U" | tr ' ' '\n' | grep -qx "$g" || warn "user $U is not in group '$g' (sudo usermod -aG $g $U, then log in again)"
done

# ── packages ──────────────────────────────────────────────────────────────────
say "Debian packages (most are already on the M5Stack image)"
sudo apt-get install -y -q i2c-tools python3-venv python3-libgpiod python3-spidev \
    python3-pil python3-numpy python3-evdev fonts-dejavu-core >/dev/null

say "Python venv $VENV (rns, lxmf, websockets, msgpack, LoRaRF)"
[ -x "$VENV/bin/python" ] || python3 -m venv --system-site-packages "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q -r requirements.txt

# ── Reticulum ─────────────────────────────────────────────────────────────────
say "Reticulum config + SX126x interface"
mkdir -p "$H/.reticulum/interfaces"
install -m 644 reticulum/SX126xInterface.py "$H/.reticulum/interfaces/"
if [ ! -f "$H/.reticulum/config" ]; then
    install -m 644 reticulum/config "$H/.reticulum/config"
    echo "installed ~/.reticulum/config"
elif grep -q "type = SX126xInterface" "$H/.reticulum/config"; then
    echo "existing ~/.reticulum/config already uses SX126xInterface — kept"
else
    install -m 644 reticulum/config "$H/.reticulum/config.cardzero"
    warn "existing ~/.reticulum/config kept. Copy the [[Cap LoRa-1262]] section from ~/.reticulum/config.cardzero into it."
fi

say "Cap power service + systemd units"
sudo install -m 755 bin/cardzero-cap-on /usr/local/bin/cardzero-cap-on
for u in cardzero-cap rnsd rns-web; do
    render "systemd/$u.service" "/etc/systemd/system/$u.service" 644
done
sudo systemctl daemon-reload
# The LCD app may start rns-web (exactly that command) without a password.
tmp=$(mktemp)
sed "s|@USER@|$U|g" sudoers/cardzero-rns-web > "$tmp"
sudo visudo -cqf "$tmp" || { echo "sudoers rule failed visudo check"; rm -f "$tmp"; exit 1; }
sudo install -m 440 -o root -g root "$tmp" /etc/sudoers.d/cardzero-rns-web
rm -f "$tmp"

# ── rns-web (chat page :8082 + WebSocket :8083) ───────────────────────────────
say "rns-web chat service (display name: $NAME)"
mkdir -p "$H/rns-web"
install -m 644 rns-web/rns-web.py rns-web/rns-index.html rns-web/textsize.js "$H/rns-web/"
sed -i "s/^DISPLAY_NAME      = .*/DISPLAY_NAME      = \"$NAME\"/" "$H/rns-web/rns-web.py"

# ── LCD app ───────────────────────────────────────────────────────────────────
if [ "$LCD" = 1 ]; then
    say "LCD chat app 'LXMF Chat' for the M5 launcher"
    mkdir -p "$H/cardzero-lcd"
    install -m 644 lcd/cz-chat.py "$H/cardzero-lcd/"
    render lcd/cz-chat /usr/local/bin/cz-chat 755
    if [ -d /usr/share/APPLaunch/applications ]; then
        sudo install -m 644 lcd/cz-chat.desktop /usr/share/APPLaunch/applications/cz-chat.desktop
        sudo install -m 644 lcd/cz-chat.png /usr/share/APPLaunch/share/images/cz-chat.png
        systemctl --user try-restart APPLaunch 2>/dev/null || warn "restart the launcher (or reboot) to see 'LXMF Chat'"
    else
        warn "M5 launcher not found (/usr/share/APPLaunch) — LCD app installed but not in a menu"
    fi
fi

# ── start ─────────────────────────────────────────────────────────────────────
say "Services: $( [ "$WEB_BOOT" = 1 ] && echo "start at boot" || echo "on demand (LXMF Chat)" )"
if [ "$WEB_BOOT" = 1 ]; then
    sudo systemctl enable cardzero-cap rnsd rns-web >/dev/null 2>&1
    sudo systemctl restart cardzero-cap
    sudo systemctl restart rnsd      # a running rns-web is PartOf=rnsd and restarts with it
    sudo systemctl start rns-web
    for i in $(seq 1 60); do
        "$VENV/bin/rnstatus" 2>/dev/null | grep -q "SX126xInterface" && systemctl is-active -q rns-web && break
        sleep 2
    done
else
    # LXMF Chat starts rns-web, which pulls in rnsd + cardzero-cap (Requires=),
    # and stops all three when it quits. Nothing runs at boot: the LoRa cap is
    # free for M5's own LoRa/GPS apps (they can't share the SX1262 with rnsd).
    sudo systemctl disable cardzero-cap rnsd rns-web >/dev/null 2>&1
    sudo systemctl stop rns-web rnsd cardzero-cap
fi

say "Status"
# rnstatus only while rnsd runs: with no rnsd it would become the shared
# instance itself and open the LoRa radio.
systemctl is-active -q rnsd && { "$VENV/bin/rnstatus" 2>/dev/null | sed -n '/SX126xInterface/,/Traffic/p' || true; }
echo "services: $(systemctl is-active cardzero-cap rnsd rns-web | paste -sd' ' || true)"   # is-active exits 3 when stopped
IP=$(hostname -I 2>/dev/null | awk '{print $1}')
echo
if [ "$WEB_BOOT" = 1 ]; then
    echo "Reticulum:  cardzero-cap, rnsd, rns-web start at boot"
else
    echo "Reticulum:  starts when you open 'LXMF Chat' (cap + rnsd + rns-web) and"
    echo "            stops when you quit it (Esc twice): radio off, LoRa cap free."
    echo "            Don't run M5's LoRa/GPS apps while LXMF Chat is open."
fi
echo "Chat page:  http://${IP:-<cardputer-ip>}:8082 (while Reticulum runs)"
[ "$LCD" = 1 ] && echo "LCD:        open 'LXMF Chat' in the launcher menu"
echo "Logs:       journalctl -u rnsd -u rns-web -f     (Reticulum log: ~/.reticulum/logfile)"
