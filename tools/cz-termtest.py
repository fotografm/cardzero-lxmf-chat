#!/usr/bin/env python3
"""cardzero: probe the APPLaunch built-in terminal (size, colours, glyphs, keys).
Shows results on screen and logs them to /tmp/cz-termtest.log. q or Esc twice quits."""
import curses, os, time, locale
try: locale.setlocale(locale.LC_ALL, "")
except locale.Error: locale.setlocale(locale.LC_ALL, "C.UTF-8")
LOG = "/tmp/cz-termtest.log"
def log(*a):
    with open(LOG, "a") as f: f.write(time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a) + "\n")
def main(scr):
    try: curses.curs_set(0)
    except curses.error: log("curs_set(0) not supported")
    h, w = scr.getmaxyx()
    log("size cols=%d lines=%d TERM=%s colors=%s can_change=%s LANG=%s" % (
        w, h, os.environ.get("TERM"), curses.COLORS if curses.has_colors() else 0,
        curses.can_change_color() if curses.has_colors() else None, os.environ.get("LANG")))
    if curses.has_colors():
        curses.start_color()
        try: curses.use_default_colors()
        except Exception: pass
        for i, c in enumerate([curses.COLOR_GREEN, curses.COLOR_RED, curses.COLOR_YELLOW,
                               curses.COLOR_CYAN, curses.COLOR_MAGENTA, curses.COLOR_WHITE], 1):
            curses.init_pair(i, c, -1)
        if curses.COLORS >= 256: curses.init_pair(7, 46, -1)   # bright green (xterm 46)
    lines = [
        ("%dx%d  TERM=%s  colors=%d" % (w, h, os.environ.get("TERM"), curses.COLORS if curses.has_colors() else 0), 6),
        ("GREEN bold  RED  YELLOW", 1),
        ("box: ┌─┐│└┘ ▀▄█ ░▒▓", 4),
        ("emoji: 📶 ✉ ✓ ✗ ●", 5),
        ("Press keys (shown below)", 3),
        ("q or Esc Esc = quit", 3),
    ]
    for y, (t, p) in enumerate(lines):
        if y >= h - 1: break
        attr = curses.color_pair(p) if curses.has_colors() else 0
        if y == 1: attr |= curses.A_BOLD
        try: scr.addstr(y, 0, t[:w - 1], attr)
        except curses.error as e: log("addstr err line", y, e)
    if curses.has_colors() and curses.COLORS >= 256 and h > 7:
        try: scr.addstr(min(6, h - 2), 0, " PING (xterm46) "[:w - 1], curses.color_pair(7) | curses.A_BOLD | curses.A_REVERSE)
        except curses.error: pass
    scr.refresh()
    last_esc = 0
    while True:
        k = scr.get_wch()
        name = repr(k) if isinstance(k, str) else (curses.keyname(k).decode() + " (%d)" % k)
        log("key", name)
        if k == curses.KEY_RESIZE:
            h, w = scr.getmaxyx(); log("resize", w, h)
        try:
            scr.move(h - 1, 0); scr.clrtoeol(); scr.addstr(h - 1, 0, ("key: " + name)[:w - 1])
        except curses.error: pass
        scr.refresh()
        if k in ("q", "Q"): break
        if k == "\x1b":
            if time.time() - last_esc < 1.5: break
            last_esc = time.time()
log("---- start pid", os.getpid())
try:
    curses.wrapper(main)
finally:
    log("---- exit")
