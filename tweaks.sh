#!/bin/bash
# cardzero optional device tweaks for the M5Stack CardputerZero (stock image).
# Run ON THE CARDPUTER as your normal user (uses sudo):
#     ./tweaks.sh slim | hdmi-desktop | silence | screen-on | all
#
#   slim       more free RAM: GPU memory 128 -> 64 MB, boot to text mode (no Pi
#              desktop; the M5 launcher keeps running), cancel the Raspberry Pi
#              first-boot "new username" dialog that otherwise blocks text-mode boot.
#              Needs a reboot. Camera apps may need more GPU memory.
#   hdmi-desktop  at boot, start the Pi desktop only if an HDMI monitor is
#              connected (needs slim's text-mode boot; run from the repo folder)
#   silence    silence the launcher's key/startup/shutdown sounds (other audio unchanged)
#   screen-on  LCD never goes dark ("Dark time" = never)
#   all        all of the above
#
# Each tweak can be run again safely. How to undo each one is in the README.
set -euo pipefail
U=$(id -un)
say() { printf '\n\033[1;32m== %s\033[0m\n' "$*"; }

slim() {
    say "slim: GPU memory, text-mode boot, first-boot dialog"
    local cfg=/boot/firmware/config.txt
    if grep -q '^gpu_mem=128$' "$cfg"; then
        sudo cp -p "$cfg" "$cfg.bak-cardzero-slim"
        sudo sed -i 's/^gpu_mem=128$/gpu_mem=64/' "$cfg"
        echo "gpu_mem 128 -> 64 (backup $cfg.bak-cardzero-slim)"
    else
        echo "gpu_mem: $(grep '^gpu_mem=' "$cfg" || echo 'not set') — left as is"
    fi
    sudo systemctl set-default multi-user.target
    if systemctl is-enabled -q userconfig 2>/dev/null; then
        sudo cancel-rename "$U"
        echo "first-boot rename dialog cancelled"
    fi
    echo "reboot to apply: sudo systemctl reboot"
}

hdmi_desktop() {
    say "hdmi-desktop: desktop at boot only with an HDMI monitor"
    local here
    here=$(cd "$(dirname "$0")" && pwd)
    sudo install -m 755 "$here/bin/cardzero-hdmi-desktop" /usr/local/bin/cardzero-hdmi-desktop
    sudo install -m 644 "$here/systemd/cardzero-hdmi-desktop.service" /etc/systemd/system/
    sudo systemctl daemon-reload
    sudo systemctl enable cardzero-hdmi-desktop.service
    [ "$(systemctl get-default)" = multi-user.target ] \
        || echo "note: default target is $(systemctl get-default) — run 'slim' too, or the desktop starts anyway"
    echo "takes effect at the next boot"
}

silence() {
    say "silence: launcher UI sounds"
    local d=/usr/share/APPLaunch/share/audio tmp f n=0
    [ -d "$d" ] || { echo "$d not found"; return; }
    tmp=$(mktemp --suffix=.wav)
    python3 -c "
import wave,sys
w=wave.open(sys.argv[1],'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100)
w.writeframes(b'\0\0'*441); w.close()" "$tmp"
    for f in startup.mp3 shutdown.wav select.mp3 key_enter.wav key_back.wav enter.wav switch.wav \
             blocked.mp3 lock.mp3 unlock.mp3 Ding2.wav launch-wizard-achievement.wav \
             launch-wizard-error.wav launch-wizard-key.wav launch-wizard-lock.wav \
             launch-wizard-notification.wav launch-wizard-unlock.wav; do
        [ -e "$d/$f" ] || continue
        if ! dpkg-divert --list "$d/$f" | grep -q .; then
            sudo dpkg-divert --quiet --local --rename --divert "$d/$f.orig" --add "$d/$f"
            n=$((n+1))
        fi
        sudo install -m 644 "$tmp" "$d/$f"
    done
    rm -f "$tmp"
    echo "$n newly silenced (originals kept as *.orig)"
    systemctl --user try-restart APPLaunch 2>/dev/null || true
}

screen_on() {
    say "screen-on: Dark time = never"
    local f="$HOME/.config/cardputerzero/config.json"
    mkdir -p "$(dirname "$f")"
    python3 - "$f" <<'EOF'
import json, os, sys
p = sys.argv[1]
d = {}
if os.path.exists(p):
    with open(p) as fh:
        d = json.load(fh)
d["dark_time"] = 0
with open(p, "w") as fh:
    json.dump(d, fh, indent=2)
print("dark_time = 0 in", p)
EOF
    systemctl --user try-restart APPLaunch 2>/dev/null || true
}

[ $# -gt 0 ] || { sed -n '2,17p' "$0"; exit 1; }
for a in "$@"; do
    case "$a" in
        slim) slim ;;
        silence) silence ;;
        screen-on) screen_on ;;
        hdmi-desktop) hdmi_desktop ;;
        all) slim; hdmi_desktop; silence; screen_on ;;
        -h|--help) sed -n '2,17p' "$0" ;;
        *) echo "unknown tweak: $a"; exit 1 ;;
    esac
done
