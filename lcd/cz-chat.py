#!/usr/bin/env python3
"""
cz-chat.py — cardzero LXMF chat on the CardputerZero's 320x170 LCD.

Front end only: talks to rns-web over its WebSocket (ws://127.0.0.1:8083),
so the LCD and the browser page (:8082) show the same nodes and chats.
Draws with PIL straight into /dev/fb0 (RGB565) and reads the built-in
keyboard with evdev (grabbed while running, so the launcher ignores it).

Screens
  Nodes : Up/Down select, Enter open chat, P or Tab ping, A announce, Esc twice quit (stops rns-web = radio off)
  Chat  : type + Enter send, Tab ping, Up/Down scroll, Esc back
  Ping  : Enter ping again, Esc close

Options
  --snapshot FILE   connect for a few seconds, render the node list to a PNG
                    instead of the LCD (for checking the layout over SSH)

Started by the M5 launcher via /usr/local/bin/cz-chat (Terminal=false).
"""
import asyncio
import json
import os
import sys
import time
import textwrap

import numpy as np
from PIL import Image, ImageDraw, ImageFont

WS_URL   = "ws://127.0.0.1:8083"
# The LCD's framebuffer number changes: with an HDMI monitor at boot the HDMI
# driver takes fb0 and the LCD becomes fb1. M5's udev rule keeps /dev/fb_lcd
# pointing at the LCD (the launcher uses it too), so prefer that.
FB_DEV   = "/dev/fb_lcd" if os.path.exists("/dev/fb_lcd") else "/dev/fb0"
KBD_DEV  = "/dev/input/by-path/platform-3f804000.i2c-event"
W, H     = 320, 170
KEYLOG   = "/tmp/cz-chat-keys.log"     # keys we don't map yet (for later)
TICK     = 5        # s between periodic redraws (clock + node ages); events redraw at once

FONT_DIR = "/usr/share/fonts/truetype/dejavu/"
F_MONO   = ImageFont.truetype(FONT_DIR + "DejaVuSansMono.ttf", 11)
F_MONO_B = ImageFont.truetype(FONT_DIR + "DejaVuSansMono-Bold.ttf", 11)
F_HOST   = ImageFont.truetype(FONT_DIR + "DejaVuSansMono-Bold.ttf", 13)
F_SMALL  = ImageFont.truetype(FONT_DIR + "DejaVuSansMono.ttf", 9)

# colours (same family as the web pages)
BG      = (10, 10, 10)
BAR     = (24, 24, 32)
TEXT    = (220, 220, 220)
MUTED   = (130, 130, 150)
GREEN   = (102, 221, 102)       # #66dd66 — hostname + Ping
OUTMSG  = (166, 227, 161)
YELLOW  = (249, 226, 175)
RED     = (243, 139, 168)
ACCENT  = (203, 166, 247)
SEL_BG  = (40, 60, 40)

CH_W = int(F_MONO.getlength("M"))           # 7 px at 11 pt
LINE = 13                                   # px per text line
COLS = (W - 8) // CH_W


def now():
    return time.time()


def age(ts):
    if not ts:
        return ""
    s = max(0, int(now() - ts))
    if s < 60:   return "%ds" % s
    if s < 3600: return "%dm" % (s // 60)
    if s < 86400: return "%dh" % (s // 3600)
    return "%dd" % (s // 86400)


class State:
    def __init__(self):
        self.my_hash = ""
        self.my_name = "cardputer"
        self.connected = False
        self.web_note = ""           # shown while not connected (starting rns-web, errors)
        self.announces = {}          # hash -> {hash,name,hops,ts}
        self.convs = {}              # hash -> {peer_hash,peer_name,ts}
        self.messages = {}           # hash -> [msg]
        self.unread = set()
        self.screen = "nodes"
        self.sel = 0
        self.peer = None
        self.compose = ""
        self.scroll = 0
        self.ping_dest = None
        self.ping_lines = []         # (text, colour)
        self.ping_busy = False
        self.toast = ""
        self.toast_until = 0

    def nodes(self):
        rows = {}
        for h, a in self.announces.items():
            rows[h] = dict(a)
        for h, c in self.convs.items():
            r = rows.setdefault(h, {"hash": h, "name": c.get("peer_name") or h[:12] + "…",
                                    "hops": -1, "ts": c.get("ts", 0)})
            r["ts"] = max(r.get("ts") or 0, c.get("ts") or 0)
        rows.pop(self.my_hash, None)
        return sorted(rows.values(), key=lambda r: -(r.get("ts") or 0))

    def name_of(self, h):
        a = self.announces.get(h) or {}
        c = self.convs.get(h) or {}
        return a.get("name") or c.get("peer_name") or (h[:12] + "…")

    def say(self, text, secs=3):
        self.toast, self.toast_until = text, now() + secs


# ── drawing ──────────────────────────────────────────────────────────────────

def draw_bar(d, st, title):
    d.rectangle([0, 0, W, 16], fill=BAR)
    d.text((4, 1), st.my_name, font=F_HOST, fill=GREEN)
    x = 4 + int(F_HOST.getlength(st.my_name)) + 8
    d.text((x, 3), title[: (W - x - 60) // CH_W], font=F_MONO, fill=ACCENT)
    clock = time.strftime("%H:%M")
    d.text((W - 4 - F_MONO.getlength(clock), 3), clock, font=F_MONO, fill=MUTED)
    dot = GREEN if st.connected else RED
    d.ellipse([W - 52, 6, W - 46, 12], fill=dot)


def draw_hint(d, text):
    d.rectangle([0, H - 12, W, H], fill=BAR)
    d.text((3, H - 11), text[: (W - 6) // int(F_SMALL.getlength("M"))], font=F_SMALL, fill=MUTED)


def draw_toast(d, st):
    if st.toast and now() < st.toast_until:
        tw = int(F_MONO.getlength(st.toast)) + 10
        x = (W - tw) // 2
        d.rectangle([x, H - 32, x + tw, H - 16], fill=(30, 50, 30), outline=GREEN)
        d.text((x + 5, H - 30), st.toast, font=F_MONO, fill=GREEN)


def render_nodes(d, st):
    nodes = st.nodes()
    draw_bar(d, st, "Nodes (%d)" % len(nodes))
    top, bottom = 18, H - 13
    rows = (bottom - top) // LINE
    if not nodes:
        d.text((8, 60), "Waiting for announces…" if st.connected else (st.web_note or "Connecting to rns-web…"),
               font=F_MONO, fill=MUTED)
    st.sel = max(0, min(st.sel, len(nodes) - 1))
    first = max(0, st.sel - rows + 1)
    for i, n in enumerate(nodes[first:first + rows]):
        idx = first + i
        y = top + i * LINE
        if idx == st.sel:
            d.rectangle([0, y - 1, W, y + LINE - 2], fill=SEL_BG)
        mark = "●" if n["hash"] in st.unread else " "
        d.text((2, y), mark, font=F_MONO, fill=YELLOW)
        hops = n.get("hops", -1)
        right = ("%dhop " % hops if hops is not None and hops >= 0 else "     ") + age(n.get("ts")).rjust(3)
        name_cols = COLS - len(right) - 3
        name = n.get("name") or n["hash"][:12]
        if len(name) > name_cols:
            name = name[: name_cols - 1] + "…"
        d.text((2 + CH_W * 2, y), name, font=F_MONO_B if idx == st.sel else F_MONO,
               fill=TEXT if idx == st.sel else (200, 200, 200))
        d.text((W - 4 - F_MONO.getlength(right), y), right, font=F_MONO, fill=MUTED)
    draw_hint(d, "F/X select  ⏎ chat  P/Tab ping  A announce  Esc×2 quit")


def wrap_msg(m):
    prefix = "> " if m.get("direction") == "out" else ""
    t = time.strftime("%H:%M", time.localtime(m.get("ts") or now()))
    body = (m.get("content") or "").replace("\r", "")
    lines = []
    for para in body.split("\n") or [""]:
        lines += textwrap.wrap(para, COLS - 6) or [""]
    out = []
    for i, ln in enumerate(lines):
        out.append(((t + " " if i == 0 else "      ") + prefix + ln, m.get("direction")))
    return out


def render_chat(d, st):
    draw_bar(d, st, st.name_of(st.peer))
    msgs = st.messages.get(st.peer)
    lines = []
    for m in (msgs or []):
        lines += wrap_msg(m)
    top, bottom = 18, H - 13 - LINE - 2
    rows = (bottom - top) // LINE
    st.scroll = max(0, min(st.scroll, max(0, len(lines) - rows)))
    view = lines[max(0, len(lines) - rows - st.scroll): len(lines) - st.scroll]
    if msgs is None:
        d.text((8, 60), "Loading…", font=F_MONO, fill=MUTED)
    elif not lines:
        d.text((8, 60), "No messages yet — type below", font=F_MONO, fill=MUTED)
    for i, (txt, direction) in enumerate(view):
        d.text((4, top + i * LINE), txt[:COLS], font=F_MONO,
               fill=OUTMSG if direction == "out" else TEXT)
    # compose line
    y = H - 13 - LINE - 1
    d.rectangle([0, y - 1, W, y + LINE], fill=(18, 18, 18))
    shown = st.compose[-(COLS - 3):]
    d.text((4, y), "› " + shown + "_", font=F_MONO, fill=GREEN)
    draw_hint(d, "⏎ send  Tab ping  Fn+F/X scroll  Esc back")


def render_ping(d, st):
    bx, by, bw, bh = 8, 20, W - 16, H - 36
    d.rectangle([bx, by, bx + bw, by + bh], fill=(16, 22, 16), outline=GREEN, width=2)
    title = "PING " + st.name_of(st.ping_dest)
    d.text((bx + 6, by + 3), title[: (bw - 12) // int(F_MONO_B.getlength("M"))], font=F_MONO_B, fill=GREEN)
    y = by + 3 + LINE + 2
    maxl = (bh - LINE - 8) // LINE
    for txt, col in st.ping_lines[-maxl:]:
        for part in (textwrap.wrap(txt, (bw - 12) // CH_W) or [""]):
            if y > by + bh - LINE:
                break
            d.text((bx + 6, y), part, font=F_MONO, fill=col)
            y += LINE
    draw_hint(d, ("…pinging" if st.ping_busy else "⏎ ping again") + "   Esc close")


def render(st):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    if st.screen == "chat":
        render_chat(d, st)
    else:
        render_nodes(d, st)
    if st.screen == "ping":
        render_ping(d, st)
    draw_toast(d, st)
    return img


def to_rgb565(img):
    a = np.asarray(img, dtype=np.uint16)
    v = ((a[:, :, 0] >> 3) << 11) | ((a[:, :, 1] >> 2) << 5) | (a[:, :, 2] >> 3)
    return v.astype("<u2").tobytes()


# ── keyboard ─────────────────────────────────────────────────────────────────

PLAIN = {"SPACE": " ", "COMMA": ",", "DOT": ".", "SLASH": "/", "SEMICOLON": ";",
         "APOSTROPHE": "'", "LEFTBRACE": "[", "RIGHTBRACE": "]", "BACKSLASH": "\\",
         "GRAVE": "`", "MINUS": "-", "EQUAL": "=",
         "KPPLUS": "+", "KPMINUS": "-", "KPASTERISK": "*", "KPDOT": ".", "KPSLASH": "/"}
SHIFTED = {"1": "!", "2": "@", "3": "#", "4": "$", "5": "%", "6": "^", "7": "&", "8": "*",
           "9": "(", "0": ")", "COMMA": "<", "DOT": ">", "SLASH": "?", "SEMICOLON": ":",
           "APOSTROPHE": '"', "LEFTBRACE": "{", "RIGHTBRACE": "}", "BACKSLASH": "|",
           "GRAVE": "~", "MINUS": "_", "EQUAL": "+"}


# Sym layer (linux,keymap1 in the CardputerZero overlay) sends these codes, which never
# come from the base or Fn layers. Table derived from cz-desk-mode (MIT, InstantComet).
SYM_CHAR = {
    26: "!", 27: "@", 39: "#", 40: "$", 41: "%", 43: "^", 51: "&", 52: "*", 53: "(", 94: ")",
    55: "~", 69: "`", 70: "_", 71: "-", 72: "+", 73: "=", 74: "[", 75: "]", 76: "{", 77: "}",
    79: ";", 80: ":", 81: "'", 82: '"', 83: "<", 85: ">", 86: "\\", 89: "|", 90: ",", 91: ".",
    92: "/", 93: "?",
}
MODIFIERS = {"CD", "DVD", "LEFTCTRL", "LEFTALT", "RIGHTCTRL", "RIGHTALT"}   # CD = Sym, DVD = Fn


def key_char(name, shift):
    if len(name) == 1 and name.isalpha():
        return name.upper() if shift else name.lower()
    if len(name) == 1 and name.isdigit():
        return SHIFTED[name] if shift else name
    if name.startswith("KP") and name[2:].isdigit():
        return name[2:]
    if shift and name in SHIFTED:
        return SHIFTED[name]
    return PLAIN.get(name)


class App:
    def __init__(self, snapshot=None):
        self.st = State()
        self.snapshot = snapshot
        self.ws = None
        self.dirty = asyncio.Event()
        self.quit = asyncio.Event()
        self.shift = False
        self.esc_t = 0               # time of the first Esc on the node list
        self.fb = None

    def mark(self):
        self.dirty.set()

    async def send(self, obj):
        if self.ws is not None:
            try:
                await self.ws.send(json.dumps(obj))
            except Exception:
                pass

    # rns-web events
    def on_event(self, m):
        st, t = self.st, m.get("type")
        if t == "identity":
            st.my_hash = m.get("hash", "")
            st.my_name = m.get("name") or st.my_name
        elif t == "announces":
            for a in m.get("announces", []):
                st.announces[a["hash"]] = a
        elif t == "announce":
            a = m.get("announce") or {}
            if a.get("hash"):
                st.announces[a["hash"]] = a
        elif t == "announce_remove":
            old, new = m.get("hash"), m.get("new_hash")
            st.announces.pop(old, None)
            if st.peer == old and new:
                st.peer = new
        elif t == "announces_cleared":
            st.announces.clear()
            st.convs.clear()
        elif t == "conversations":
            st.convs = {c["peer_hash"]: c for c in m.get("conversations", []) if c.get("peer_hash")}
        elif t == "conversation":
            st.messages[m.get("peer_hash")] = m.get("messages") or []
        elif t == "message":
            msg = m.get("msg") or {}
            h = msg.get("peer_hash")
            if h:
                if h in st.messages:
                    st.messages[h].append(msg)
                c = st.convs.setdefault(h, {"peer_hash": h, "peer_name": msg.get("peer_name"), "ts": 0})
                c["ts"] = msg.get("ts") or now()
                if msg.get("direction") == "in" and not (st.screen == "chat" and st.peer == h):
                    st.unread.add(h)
                    st.say("New message: " + st.name_of(h)[:24], 4)
        elif t == "announce_sent":
            st.say("Announced")
        elif t == "ping_status" and m.get("dest") == st.ping_dest:
            st.ping_lines.append((m.get("text", ""), MUTED))
        elif t == "ping_result" and m.get("dest") == st.ping_dest:
            st.ping_busy = False
            r = m.get("result") or {}
            if r.get("ok"):
                st.ping_lines.append(("Reply: %s ms" % r.get("rtt_ms", "?"), GREEN))
                st.ping_lines.append(("Hops %s via %s" % (r.get("hops"), (r.get("iface") or "").split("[")[0]), TEXT))
                if r.get("next_hop"):
                    st.ping_lines.append(("Relay <%s…>" % r["next_hop"][:12], TEXT))
                sig = []
                if r.get("rssi") is not None: sig.append("RSSI %s dBm" % r["rssi"])
                if r.get("snr") is not None:  sig.append("SNR %s dB" % r["snr"])
                if sig:
                    st.ping_lines.append(("  ".join(sig), YELLOW))
            else:
                st.ping_lines.append(("No reply: " + str(r.get("error", "?")), RED))
        self.mark()

    async def start_web(self):
        """rns-web does not start at boot (radio silence until this app is opened).
        Start it via the sudoers rule installed by install.sh (exactly this command)."""
        self.last_start = now()
        self.st.web_note = "Starting Reticulum (radio goes live)…"
        self.mark()
        try:
            p = await asyncio.create_subprocess_exec(
                "sudo", "-n", "/usr/bin/systemctl", "start", "--no-block", "rns-web.service",
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            rc = await p.wait()
        except Exception:
            rc = -1
        if rc != 0:
            self.st.web_note = "Can't start rns-web (sudo rule missing?)"
            self.mark()

    def show(self, text, colour):
        """Full-screen status line (used while quitting)."""
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        draw_bar(d, self.st, "LXMF Chat")
        d.text(((W - F_MONO_B.getlength(text)) // 2, 75), text, font=F_MONO_B, fill=colour)
        try:
            self.fb.seek(0)
            self.fb.write(to_rgb565(img))
        except Exception:
            pass

    async def stop_web(self):
        """Quitting the app = radio off AND LoRa cap released: stop rns-web, rnsd
        and cardzero-cap (cap 5 V off). rnsd holds the SX1262's GPIO lines, so
        M5's LoRa/GPS apps can only use the cap when it is stopped.
        Allowed by the sudoers rule installed by install.sh."""
        self.show("Stopping Reticulum (radio off)…", YELLOW)
        try:
            p = await asyncio.create_subprocess_exec(
                "sudo", "-n", "/usr/bin/systemctl", "stop",
                "rns-web.service", "rnsd.service", "cardzero-cap.service",
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            rc = await asyncio.wait_for(p.wait(), 20)
        except Exception:
            rc = -1
        if rc == 0:
            self.show("Radio off - LoRa cap free", GREEN)
        else:
            self.show("Could not stop Reticulum!", RED)
        await asyncio.sleep(1.5)

    async def ws_loop(self):
        import websockets
        self.last_start = 0
        while not self.quit.is_set():
            try:
                async with websockets.connect(WS_URL, max_size=None) as ws:
                    self.ws = ws
                    self.st.connected = True
                    self.st.web_note = ""
                    self.mark()
                    for c in ("get_identity", "get_announces", "get_conversations"):
                        await ws.send(json.dumps({"cmd": c}))
                    if self.st.peer:
                        await ws.send(json.dumps({"cmd": "get_messages", "peer_hash": self.st.peer}))
                    async for raw in ws:
                        try:
                            self.on_event(json.loads(raw))
                        except Exception:
                            pass
            except Exception:
                pass
            self.ws = None
            self.st.connected = False
            self.mark()
            # Not reachable: start rns-web, then keep trying to connect (it takes
            # 10-20 s to come up). Retry the start at most once a minute.
            if not self.snapshot and now() - self.last_start > 60:
                await self.start_web()
            await asyncio.sleep(2)

    # actions
    async def start_ping(self, h):
        if not h:
            return
        st = self.st
        st.ping_dest, st.ping_busy = h, True
        st.ping_lines = [(time.strftime("%H:%M:%S") + " sending…", MUTED)]
        st.screen_before_ping = st.screen
        st.screen = "ping"
        self.mark()
        await self.send({"cmd": "ping", "dest": h})

    async def open_chat(self, h):
        st = self.st
        st.peer, st.screen, st.scroll = h, "chat", 0
        st.unread.discard(h)
        st.messages.pop(h, None)
        self.mark()
        await self.send({"cmd": "get_messages", "peer_hash": h})

    async def on_key(self, name, code=None):
        st = self.st
        if name in MODIFIERS:
            return
        if st.screen == "ping":
            if name == "ESC":
                st.screen = getattr(st, "screen_before_ping", "nodes")
            elif name == "ENTER" and not st.ping_busy:
                await self.start_ping(st.ping_dest)
            self.mark()
            return
        if st.screen == "nodes":
            nodes = st.nodes()
            # CardputerZero convention (launcher, Desk Mode): F = up, X = down;
            # Fn+F / Fn+X send real UP/DOWN codes, handled too.
            name = {"F": "UP", "X": "DOWN"}.get(name, name)
            if name == "UP":
                st.sel = max(0, st.sel - 1)
            elif name == "DOWN":
                st.sel = min(len(nodes) - 1, st.sel + 1)
            elif name in ("PAGEUP",):
                st.sel = max(0, st.sel - 8)
            elif name in ("PAGEDOWN",):
                st.sel = min(len(nodes) - 1, st.sel + 8)
            elif name == "ENTER" and nodes:
                await self.open_chat(nodes[st.sel]["hash"])
            elif name in ("P", "TAB") and nodes:
                await self.start_ping(nodes[st.sel]["hash"])
            elif name == "A":
                await self.send({"cmd": "announce_now"})
                st.say("Announcing…")
            elif name == "ESC":
                # Two presses within 2 s, so a stray Esc doesn't close the chat
                if now() - self.esc_t < 2:
                    self.quit.set()
                else:
                    self.esc_t = now()
                    st.say("Press Esc again to quit", 2)
            self.mark()
            return
        # chat
        if name == "ESC":
            st.screen, st.compose = "nodes", ""
        elif name == "TAB":
            await self.start_ping(st.peer)
        elif name == "ENTER":
            text = st.compose.strip()
            if text:
                await self.send({"cmd": "send", "dest": st.peer, "content": text})
                st.compose, st.scroll = "", 0
        elif name in ("BACKSPACE", "DELETE"):
            st.compose = st.compose[:-1]
        elif name == "UP":
            st.scroll += 1
        elif name == "DOWN":
            st.scroll = max(0, st.scroll - 1)
        else:
            ch = SYM_CHAR.get(code) if code in SYM_CHAR else key_char(name, self.shift)
            if ch is not None:
                if len(st.compose) < 500:
                    st.compose += ch
            else:
                with open(KEYLOG, "a") as f:
                    f.write("%s unmapped %s shift=%s\n" % (time.strftime("%H:%M:%S"), name, self.shift))
        self.mark()

    async def kbd_loop(self):
        import evdev
        from evdev import ecodes
        dev = evdev.InputDevice(KBD_DEV)
        try:
            dev.grab()
        except Exception:
            pass
        try:
            async for ev in dev.async_read_loop():
                if ev.type != ecodes.EV_KEY:
                    continue
                n = ecodes.KEY.get(ev.code, str(ev.code))
                n = (n[0] if isinstance(n, (list, tuple)) else n).replace("KEY_", "")
                if n in ("LEFTSHIFT", "RIGHTSHIFT"):
                    self.shift = ev.value != 0
                    continue
                with open(KEYLOG, "a") as f:     # every key event (code/name/value), for mapping
                    f.write("%s ev code=%d %s value=%d shift=%s screen=%s\n" % (
                        time.strftime("%H:%M:%S"), ev.code, n, ev.value, self.shift, self.st.screen))
                if ev.value in (1, 2):           # press + autorepeat
                    await self.on_key(n, ev.code)
                if self.quit.is_set():
                    break
        finally:
            try:
                dev.ungrab()
            except Exception:
                pass

    async def render_loop(self):
        last_tick = 0
        while not self.quit.is_set():
            try:
                await asyncio.wait_for(self.dirty.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                pass
            # Events (announce, message, ping…) redraw at once; otherwise refresh
            # the clock and node ages every TICK s (the timer restarts after any
            # redraw). One redraw costs ~50 ms CPU on the CM0, so 5 s is ~1 % of a core.
            if not self.dirty.is_set() and now() - last_tick < TICK and not (
                    self.st.toast and self.st.toast_until and now() > self.st.toast_until):
                continue
            if self.st.toast and now() > self.st.toast_until:
                self.st.toast = ""
            self.dirty.clear()
            last_tick = now()
            img = render(self.st)
            if self.fb:
                self.fb.seek(0)
                self.fb.write(to_rgb565(img))
                self.fb.flush()
            await asyncio.sleep(0.03)     # coalesce bursts of events

    async def run(self):
        if self.snapshot:
            t = asyncio.create_task(self.ws_loop())
            await asyncio.sleep(4)
            self.quit.set()
            t.cancel()
            render(self.st).save(self.snapshot)
            print("saved", self.snapshot, "nodes:", len(self.st.nodes()))
            return
        self.fb = open(FB_DEV, "r+b", buffering=0)
        tasks = [asyncio.create_task(c) for c in (self.ws_loop(), self.kbd_loop(), self.render_loop())]
        await self.quit.wait()
        for t in tasks:          # ws_loop first: it would start rns-web again
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.stop_web()
        try:
            self.fb.seek(0)
            self.fb.write(b"\x00" * (W * H * 2))
        except Exception:
            pass
        self.fb.close()


def main():
    snap = None
    if "--snapshot" in sys.argv:
        snap = sys.argv[sys.argv.index("--snapshot") + 1]
    try:
        asyncio.run(App(snap).run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
