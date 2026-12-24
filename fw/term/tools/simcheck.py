#!/usr/bin/env python3
# simcheck.py - run one build of the RVPC terminal firmware in the project's
#               simulator (emu/ch32emu) and check what it does
#
# Part of the RVPC Forth terminal firmware.  GPL-3.0-only, see main.S.
#
# usage: python3 -I tools/simcheck.py BUILD_DIR [--emu PATH] [--nm PROG]
#                                     [--only SCENARIO,...] [-v]
#        ("make sim" and "make sim4" call it)
#
# BUILD_DIR holds term.elf and term.bin (see the Makefile).  Everything the
# simulator writes goes to BUILD_DIR/sim/.  Exit status 0 = all checks
# passed, 1 = at least one failed, 2 = could not run.
#
# What is checked (each scenario is one or two simulator runs):
#
#   idle    sync timing (line period, lines per frame, sync widths), the
#           banner, typed text in the screen buffer, and the last frame:
#           every one of the 576 visible scan lines must show exactly the
#           pixels that the screen buffer and the font call for, at the
#           cycle where VID_HPOS puts them.  That one comparison covers
#           "not blank", "no line lost or dark", "no line displaced" and
#           "columns straight".  Also: the longest line interrupt must
#           end before the next one is due, and none may be missed.
#   typing  the frames drawn while keys arrive: no scan line may be dark,
#           displaced or wrong.  (Lines that show old and new text side
#           by side, or the cursor where it was a frame ago, are counted
#           and reported: the text changed while the line was drawn.)
#   edit    keyboard decoding (Shift, Ctrl, Caps Lock, the cursor keys,
#           other extended keys), backspace, Enter, Ctrl-L, wrap and
#           scrolling, against a model of the terminal.
#   f1      video_off / video_on: black picture with sync, the foreground
#           count goes up, keys typed meanwhile arrive (by the keyboard
#           clock interrupt, which is only used then), the picture comes
#           back.
#   flash   F2 / F3 with the video running, with the simulator's two flash
#           models; text and flash contents are checked, what the picture
#           does meanwhile is reported.
#   costs   the idle picture again with taken branches 2 cycles cheaper
#           and 2 cycles dearer: nothing may go dark or out of step.
#
# The cycle figures printed are the simulator's model of the chip, not
# measurements (see emu/README.md and rvpc.inc section 2).

import os
import re
import subprocess
import sys
import zlib

WHITE, SYNC = 255, 85


class Failed(Exception):
    pass


# ------------------------------------------------------------------ helpers
def read_symbols(elf, nm):
    out = subprocess.run([nm, elf], check=True, capture_output=True, text=True).stdout
    syms = {}
    for line in out.splitlines():
        p = line.split()
        if len(p) == 3:
            syms[p[2]] = int(p[0], 16)
    return syms


def read_png(path):
    """Greyscale PNG as written by ch32emu -> (width, height, [bytes per row])."""
    data = open(path, "rb").read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise Failed("%s is not a PNG file" % path)
    pos, idat, hdr = 8, b"", None
    while pos < len(data):
        n = int.from_bytes(data[pos:pos + 4], "big")
        typ = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + n]
        if typ == b"IHDR":
            hdr = body
        elif typ == b"IDAT":
            idat += body
        pos += 12 + n
    w = int.from_bytes(hdr[0:4], "big")
    h = int.from_bytes(hdr[4:8], "big")
    depth, ctype = hdr[8], hdr[9]
    if ctype != 0 or depth not in (1, 2, 4, 8):
        raise Failed("%s: unexpected PNG format" % path)
    raw = zlib.decompress(idat)
    rowb = 1 + (w * depth + 7) // 8
    per = 8 // depth
    top = (1 << depth) - 1
    table = [bytes(((b >> (8 - depth * (k + 1))) & top) * 255 // top for k in range(per))
             for b in range(256)]
    rows = []
    for y in range(h):
        r = raw[y * rowb:(y + 1) * rowb]
        if r[0] != 0:
            raise Failed("%s: PNG filter type %d not supported" % (path, r[0]))
        rows.append(b"".join(map(table.__getitem__, r[1:]))[:w])
    return w, h, rows


class Build:
    def __init__(self, bdir, emu, nm, verbose, name="term", out="sim"):
        """name, out: the Forth's tests (../forth/tools/forthtest.py) use the
        picture checks of this class on their own build."""
        self.dir = bdir
        self.emu = emu
        self.verbose = verbose
        self.elf = os.path.join(bdir, name + ".elf")
        self.out = os.path.join(bdir, out)
        os.makedirs(self.out, exist_ok=True)
        s = self.syms = read_symbols(self.elf, nm)
        with open(os.path.join(bdir, name + ".bin"), "rb") as f:
            image = f.read()
        self.font = image[s["font"]:s["font_end"]]      # codes 0x20.. (with gfx.inc: ..0x9F)
        self.cols, self.rows = s["VID_COLS"], s["VID_ROWS"]
        self.period, self.lines = s["VID_H_PERIOD"], s["VID_V_LINES"]
        self.vtop = s["VID_VTOP"]
        self.x0 = s["VID_HPOS"] + s["VID_HPOS_LAG"]
        self.unrolled = s["vid_pixels_end"] - s["vid_pixels"] >= 64 * self.cols
        if self.unrolled:
            self.cells, self.skip = self.cols, 0
        else:
            self.cells = (s["vid_pixels_end"] - s["vid_pixels"]) // 64
            self.skip = -self.cols % self.cells
        # cycles the looped routine spends per turn in the simulator's default
        # model: "beqz" not taken (1) after the turn's first part, and 2 x "addi"
        # (one is 2 cycles if the step does not fit a 2-byte addi) + "j" (5) at
        # its end
        self.gap = 0 if self.unrolled else (7 if 4 * self.cells <= 31 else 8)
        # the last pixel of a line: 4 cycles, looped: taken "beqz" + 2
        self.last = 4 if self.unrolled else 6
        self.frame_ms = self.period * self.lines / 48000.0
        self.failures = []
        self.report = []

    # -------------------------------------------------------------- running
    def run(self, name, ms, args):
        """Run the simulator; returns its stderr text."""
        cmd = [self.emu, self.elf, "--ms", str(ms)] + args
        if self.verbose:
            print("    $ " + " ".join(cmd))
        p = subprocess.run(cmd, capture_output=True)
        text = p.stderr.decode("latin-1")
        with open(os.path.join(self.out, name + ".log"), "w") as f:
            f.write(" ".join(cmd) + "\n" + text)
        if p.returncode != 0:
            raise Failed("%s: simulator exit status %d" % (name, p.returncode))
        return text

    def path(self, name):
        return os.path.join(self.out, name)

    def dump_args(self, at=None):
        s = self.syms
        base, end = s["DRV_VARS"], s["DRV_RAM_END"]
        return ["--dump", "0x%X:%d%s" % (base, end - base, "" if at is None else "@%g" % at)]

    @staticmethod
    def dumps(text):
        """All hex dumps in a simulator log: list of (first address, bytes)."""
        out = []
        for line in text.splitlines():
            if line.startswith("dump "):
                out.append([None, bytearray()])
                continue
            m = re.match(r"([0-9a-f]{8}): ((?:[0-9a-f]{2} ?| )+)\|", line)
            if m and out:
                if out[-1][0] is None:
                    out[-1][0] = int(m.group(1), 16)
                out[-1][1] += bytes.fromhex(m.group(2).replace(" ", ""))
        return [(a, bytes(b)) for a, b in out]

    def screen_of(self, dump):
        """(text rows, cursor row, cursor column) from a dump made with dump_args()."""
        addr, data = dump
        s = self.syms
        o = s["vid_screen"] - addr
        rows = [data[o + r * self.cols:o + (r + 1) * self.cols].decode("latin-1")
                for r in range(self.rows)]
        return rows, data[s["term_row"] - addr], data[s["term_col"] - addr]

    @staticmethod
    def stats(text):
        st = {}
        m = re.search(r"line period (\d+) cycles.*\(min (\d+), max (\d+)", text)
        if m:
            st["period"] = tuple(map(int, m.groups()))
        m = re.search(r"video: (\d+) lines per frame", text)
        if m:
            st["lines"] = int(m.group(1))
        m = re.search(r"HSync pulse (\d+) cycles.*polarity (\w+)", text)
        if m:
            st["hsync"] = (int(m.group(1)), m.group(2))
        m = re.search(r"VSync pulse .*= ([\d.]+) lines, polarity (\w+)", text)
        if m:
            st["vsync"] = (float(m.group(1)), m.group(2))
        m = re.search(r"over the run.*line period (\d+)\.\.(\d+) cycles, frame period (\d+)\.\.(\d+)", text)
        if m:
            st["run"] = tuple(map(int, m.groups()))
        m = re.search(r"foreground\s+([\d.]+) %", text)
        if m:
            st["fg"] = float(m.group(1))
        m = re.search(r"accounting window ([\d.]+) \.\. ([\d.]+) ms", text)
        if m:
            st["window"] = (float(m.group(1)), float(m.group(2)))
        for irq, key in ((38, "tim2"), (20, "kbd"), (35, "tim1")):
            m = re.search(r"irq %d .*?(\d+) entries, longest (\d+) cycles, latency min/avg/max (\d+)/([\d.]+)/(\d+)"
                          % irq, text)
            if m:
                st[key] = dict(entries=int(m.group(1)), longest=int(m.group(2)),
                               lat_max=int(m.group(5)))
        m = re.search(r"stalled[^\n]*?(\d+) cycles", text)
        if m:
            st["stall"] = int(m.group(1))
        return st

    # ------------------------------------------------------------- pictures
    def cell_x(self, col, gap=None):
        """First cycle of a character cell, relative to the first pixel of the line.
        gap = cycles of the looped routine's "addi; j"."""
        if self.unrolled:
            return 33 * col
        return (33 * col + 1 * ((col + self.skip) // self.cells)
                + (self.gap if gap is None else gap) * (col // self.cells))

    def expected_line(self, text_row, grow, cursor_col, x0, gap):
        """One scan line as the monitor should see it: bytes, one per cycle."""
        row = bytearray(self.period)
        row[:self.syms["VID_H_SYNC"]] = bytes([SYNC]) * self.syms["VID_H_SYNC"]
        for col, ch in enumerate(text_row):
            code = ord(ch)
            bits = self.font[(code - 0x20) * 8 + grow] if 0x20 <= code < 0x20 + len(self.font) // 8 else 0
            if col == cursor_col or cursor_col == "all":
                bits ^= 0xFF
            cx = x0 + self.cell_x(col, gap)
            # a pixel lasts until the next one is written: 4 cycles, but the
            # 8th of a cell lasts until the first of the next cell (5, or 5 +
            # gap); the very last one is ended by the handler
            last = self.last + (0 if gap is None or self.unrolled else gap - self.gap)
            nxt = x0 + self.cell_x(col + 1, gap) if col + 1 < self.cols else cx + 28 + last
            for b in range(8):
                if bits >> b & 1:
                    end = cx + 4 * b + 4 if b < 7 else nxt
                    row[cx + 4 * b:end] = bytes([WHITE]) * (end - cx - 4 * b)
        return bytes(row)

    def examine(self, png, dumps, x0=None, gap=None):
        """Compare a frame with what the screen buffer(s) in 'dumps' call for.
        A scan line is good if it is exactly right for ANY of the dumps (the
        screen may have changed while the frame was drawn), with the cursor
        cell plain or inverted.  Returns a dict of counts and a description
        of the first bad line."""
        x0 = self.x0 if x0 is None else x0
        w, h, px = read_png(png)
        if w != self.period or h != self.lines:
            raise Failed("%s is %dx%d, expected %dx%d" % (png, w, h, self.period, self.lines))
        white = bytes([WHITE])
        screens = [self.screen_of(d) for d in dumps]
        res = dict(lit=0, dark=0, late=0, garbled=0, stray=0, torn=0, shift=0, first=None, lit_x=None)
        # cell boundaries: a glyph line is expanded a quarter of the columns
        # per scan line, so text that changes meanwhile can show old cells
        # beside new ones for one frame ("torn": counted, not an error)
        bounds = [0] + [x0 + self.cell_x(c, gap) for c in range(self.cols)] + [self.period]
        cache = {}
        for y in range(h):
            v = y - self.vtop
            row = px[y]
            if not 0 <= v < 576:
                if white in row:
                    res["stray"] += 1
                    res["first"] = res["first"] or "pixels on scan line %d, outside the picture" % y
                continue
            f = row.find(white)
            if f >= 0:
                res["lit"] += 1
                if res["lit_x"] is None or f < res["lit_x"]:
                    res["lit_x"] = f
            trow, grow = divmod(v // 4, 8)
            cands = []
            for rows, crow, ccol in screens:
                for cur in ((None, ccol) if crow == trow else (None,)):
                    key = (rows[trow], grow, cur)
                    if key not in cache:
                        cache[key] = self.expected_line(rows[trow], grow, cur, x0, gap)
                    cands.append(cache[key])
            if row in cands:
                continue
            # ... and the cursor may have been in any cell of the row then
            for rows, crow, ccol in screens:
                key = (rows[trow], grow, "all")
                if key not in cache:
                    cache[key] = self.expected_line(rows[trow], grow, "all", x0, gap)
                cands.append(cache[key])
            if all(any(c[a:e] == row[a:e] for c in cands) for a, e in zip(bounds, bounds[1:])):
                res["torn"] += 1
                continue
            del cands[-len(screens):]
            want = cands[-2] if len(cands) > 1 and screens[-1][1] == trow else cands[-1]
            if f < 0:
                res["dark"] += 1
                what = "is dark"
            else:
                shift = 0
                for c in cands:
                    body = c[self.syms["VID_H_SYNC"]:]
                    if white not in body:
                        continue
                    for k in range(1, 400):
                        if row[self.syms["VID_H_SYNC"] + k:] == body[:-k] and white not in body[-k:]:
                            shift = k
                            break
                    if shift:
                        break
                if shift:
                    res["late"] += 1
                    res["shift"] = max(res["shift"], shift)
                    what = "is drawn %d cycles late" % shift
                else:
                    res["garbled"] += 1
                    wf = want.find(white)
                    what = "is wrong (first pixel at %d, expected %s)" % (f, wf if wf >= 0 else "none")
            res["first"] = res["first"] or "scan line %d (text row %d %r) %s" % (y, trow, screens[-1][0][trow], what)
        res["bad"] = res["dark"] + res["late"] + res["garbled"] + res["stray"]
        return res

    def check_content(self, png, dump, what, x0=None, gap=None):
        """The frame must be exactly what the screen buffer and the font call for."""
        res = self.examine(png, [dump], x0, gap)
        if res["lit"] == 0:
            raise Failed("%s: the frame is blank" % what)
        if res["bad"]:
            raise Failed("%s: %d dark, %d late, %d garbled, %d stray scan lines; first: %s"
                         % (what, res["dark"], res["late"], res["garbled"], res["stray"], res["first"]))
        return res["lit_x"]

    # ------------------------------------------------------------ bookkeeping
    def check(self, cond, msg):
        if not cond:
            self.failures.append(msg)
            print("    FAIL: " + msg)
        return cond

    def note(self, msg):
        self.report.append(msg)
        print("    " + msg)


# ---------------------------------------------------------------- PS/2 input
def tap(code, ext=False):
    return ([0xE0] if ext else []) + [code] + ([0xE0] if ext else []) + [0xF0, code]


def ps2_arg(events, start_ms, step_ms):
    """events: list of byte lists, one list per key event; returns (--ps2 argument, end time)."""
    parts = []
    t = start_ms
    for ev in events:
        parts.append("%g:%02X" % (t, ev[0]))
        parts += ["%02X" % b for b in ev[1:]]
        t += step_ms
    return ",".join(parts), t


class TermModel:
    """What term_emit does (term.S) and how the demo feeds it (demo.S)."""

    def __init__(self, cols, rows, chars=96):
        """chars: the number of glyphs in the font, from code 0x20 on; more
        than 96 means that the build has graphics characters (TERM_GFX)."""
        self.cols, self.rows, self.chars = cols, rows, chars
        self.cls()

    def cls(self):
        self.s = [[" "] * self.cols for _ in range(self.rows)]
        self.r = self.c = 0

    def lf(self):
        if self.r + 1 < self.rows:
            self.r += 1
        else:
            self.s = self.s[1:] + [[" "] * self.cols]

    def emit(self, ch):
        ch &= 0xFF if self.chars > 96 else 0x7F
        if ch >= 0x20 + self.chars:
            pass
        elif ch >= 0x20:
            self.s[self.r][self.c] = chr(ch)
            self.c += 1
            if self.c == self.cols:
                self.c = 0
                self.lf()
        elif ch == 8:
            self.c = max(self.c - 1, 0)
        elif ch == 10:
            self.lf()
        elif ch == 12:
            self.cls()
        elif ch == 13:
            self.c = 0

    def key(self, code):
        if code == 13:
            self.emit(13); self.emit(10)
        elif code == 8:
            self.emit(8); self.emit(32); self.emit(8)
        elif code < 0x80:
            self.emit(code)

    def text(self):
        return ["".join(r) for r in self.s]


# ------------------------------------------------------------------ scenarios
def scenario_idle(b):
    typed = "Hello Forth 123"
    end = 2400
    png = b.path("idle.png")
    text = b.run("idle", end, ["--keys", "@500:" + typed, "--png", png, "--stats",
                               "--stats-from", "200"] + b.dump_args())
    st = b.stats(text)
    s = b.syms
    b.check(st.get("period") == (b.period,) * 3, "line period %s, expected %d cycles" % (st.get("period"), b.period))
    b.check(st.get("lines") == b.lines, "%s lines per frame, expected %d" % (st.get("lines"), b.lines))
    b.check(st.get("hsync") == (s["VID_H_SYNC"], "positive"), "HSync %s, expected %d cycles positive"
            % (st.get("hsync"), s["VID_H_SYNC"]))
    b.check(st.get("vsync") == (float(s["VID_V_SYNC"]), "positive"), "VSync %s, expected %d lines positive"
            % (st.get("vsync"), s["VID_V_SYNC"]))
    b.check(st.get("run") == (b.period, b.period, b.period * b.lines, b.period * b.lines),
            "line/frame period not constant over the run: %s" % (st.get("run"),))
    b.note("sync: line %d cycles = %.3f kHz, %d lines, %.2f Hz, HSync %d cycles, VSync %d lines"
           % (b.period, 48000.0 / b.period, b.lines, 48e6 / b.period / b.lines, s["VID_H_SYNC"], s["VID_V_SYNC"]))

    rows, crow, ccol = b.screen_of(b.dumps(text)[-1])
    mode = "RVPC %dx%d@%dHz %s" % (b.cols, b.rows, s["VID_HZ"], "U" if b.unrolled else "L")
    b.check(rows[0].startswith(mode), "banner: %r, expected %r" % (rows[0], mode))
    b.check(rows[4].rstrip() == typed, "typed text: %r, expected %r" % (rows[4].rstrip(), typed))
    b.check((crow, ccol) == (4, len(typed)), "cursor at %s" % ((crow, ccol),))
    m = re.search(r"(\d+)$", rows[0])
    b.meter = int(m.group(1)) if m else 0
    b.check(b.meter > 0, "no load meter value at the end of the top line: %r" % rows[0])
    nums = re.findall(r"\d+", rows[1] + rows[2])
    b.check(nums == [str(s["font"]), str(s["font_end"] - s["font"]), str(s["DRV_RAM_SIZE"]), str(s["image_end"])],
            "sizes in the banner: %s" % nums)
    try:
        lit = b.check_content(png, b.dumps(text)[-1], "idle frame")
        b.check(lit == b.x0, "first pixel at cycle %d of the line, expected VID_HPOS + VID_HPOS_LAG = %d"
                % (lit, b.x0))
        b.note("picture: all 576 scan lines match screen buffer and font; first pixel %d cycles after "
               "HSync start, last %d" % (lit, b.x0 + b.cell_x(b.cols - 1) + 32))
    except Failed as e:
        b.check(False, str(e))

    t2 = st.get("tim2")
    if b.check(t2 is not None, "no TIM2 interrupt statistics"):
        margin = b.period - t2["longest"]
        b.check(margin >= 8, "longest line interrupt %d cycles: only %d short of the line period"
                % (t2["longest"], margin))
        lines = (st["window"][1] - st["window"][0]) * 48000.0 / b.period
        b.check(abs(t2["entries"] - lines) <= 1.5, "%d line interrupts in a window of %.1f lines"
                % (t2["entries"], lines))
        b.note("line interrupt: longest %d of %d cycles (margin %d); none missed; entered up to %d cycles "
               "late (once a frame, on a blanked line, behind the frame interrupt)"
               % (t2["longest"], b.period, margin, t2["lat_max"]))
        b.margin, b.longest = margin, t2["longest"]
    b.check("kbd" not in st or st["kbd"]["entries"] == 0, "keyboard interrupt taken with the screen on")
    # foreground share with nothing going on
    text = b.run("idle-share", 1000, ["--stats", "--stats-from", "200"])
    b.fg_on = b.stats(text).get("fg")
    b.note("foreground share of the CPU, screen on: %.1f %%" % b.fg_on)


def scenario_typing(b):
    keys = "The quick brown fox, 01"[:b.cols - 1]
    start, key_ms = 300, 60
    end = start + key_ms * len(keys) + 100
    args, names = b.dump_args(start - 5), []
    for n in range(len(keys)):
        # the frame that was being drawn while the key's scan code came in
        t = start + key_ms * n + b.frame_ms - 1
        names.append(b.path("typing-%02d.png" % n))
        args += ["--snap", "%g:%s" % (t, names[-1])] + b.dump_args(t)
    text = b.run("typing", end, ["--keys", "@%d:%s" % (start, keys), "--key-ms", str(key_ms), "--stats"]
                 + args + b.dump_args())
    d = b.dumps(text)
    rows, _, _ = b.screen_of(d[-1])
    b.check(rows[4].rstrip() == keys, "typed text: %r" % rows[4].rstrip())
    tot = dict(dark=0, late=0, garbled=0, stray=0, torn=0, shift=0)
    for n, name in enumerate(names):
        res = b.examine(name, d[n:n + 2])
        b.check(res["lit"] > 0, "frame %d while typing is blank" % n)
        for k in ("dark", "late", "garbled", "stray", "torn"):
            tot[k] += res[k]
        tot["shift"] = max(tot["shift"], res["shift"])
        if res["bad"]:
            b.check(False, "while typing, frame %d: %s" % (n, res["first"]))
    st = b.stats(text)
    b.note("while typing (%d frames, each with the 11 clock edges of a scan code in it): %d dark, "
           "%d garbled scan lines; %d drawn late%s; %d showed old and new text side by side"
           % (len(names), tot["dark"], tot["garbled"], tot["late"],
              " (by up to %d cycles = %.1f pixels)" % (tot["shift"], tot["shift"] / 4) if tot["late"] else "",
              tot["torn"]))
    b.typing = tot


def scenario_edit(b):
    SH, RSH, CTRL, CAPS = 0x12, 0x59, 0x14, 0x58
    ev, keys = [], []

    def add(bytes_, code=None):
        ev.append(bytes_)
        if code is not None:
            keys.append(code)

    def key(code, expect):                      # press and release
        add([code], expect)
        add([0xF0, code])

    add([CTRL]); key(0x4B, 12); add([0xF0, CTRL])           # Ctrl-L: clear screen
    key(0x1C, ord("a")); key(0x32, ord("b")); key(0x66, 8); key(0x21, ord("c"))   # a b BS c
    key(0x5A, 13)                                           # Enter
    add([SH]); key(0x16, ord("!")); key(0x1C, ord("A")); key(0x4C, ord(":")); add([0xF0, SH])
    add([RSH]); key(0x52, ord('"')); key(0x4A, ord("?")); add([0xF0, RSH])
    key(0x1C, ord("a"))                                     # Shift released again
    key(CAPS, None); key(0x1C, ord("A")); key(0x16, ord("1"))
    add([SH]); key(0x1C, ord("a")); add([0xF0, SH])         # Caps + Shift
    key(CAPS, None); key(0x1C, ord("a"))
    for code, ch in ((0x75, "^"), (0x6B, "<"), (0x72, "v"), (0x74, ">")):  # cursor keys: the demo
        add([0xE0, code], ord(ch)); add([0xE0, 0xF0, code])                 # shows them as ^ < v >
    for code in (0x70, 0x71, 0x6C, 0x69, 0x7D, 0x7A, 0x4A, 0x5A, 0x11):    # Ins Del Home End PgUp
        add([0xE0, code]); add([0xE0, 0xF0, code])                          # PgDn keypad / Enter, AltGr: ignored
    add([0xE0, 0x12]); add([0xE0, 0x7C]); add([0xE0, 0xF0, 0x7C]); add([0xE0, 0xF0, 0x12])  # PrtSc
    key(0x4E, ord("-"))                                     # not shifted by the fake Shift
    key(0x69, ord("1")); key(0x0D, 9); key(0x76, 27)        # keypad 1, Tab, Esc
    add([0xE0, CTRL]); key(0x3A, 13); key(0x2C, ord("T") & 31); add([0xE0, 0xF0, CTRL])  # right Ctrl-M, Ctrl-T
    key(0x1A, ord("z"))                                     # overwrites column 0
    add([CTRL]); key(0x3B, 10); key(0x33, 8); add([0xF0, CTRL])     # Ctrl-J, Ctrl-H
    key(0x22, ord("x"))
    key(0x5A, 13)
    line = "0123456789abcdefghijklmnopqrstuvwxyz"
    codes = {"0": 0x45, "1": 0x16, "2": 0x1E, "3": 0x26, "4": 0x25, "5": 0x2E, "6": 0x36, "7": 0x3D,
             "8": 0x3E, "9": 0x46, "a": 0x1C, "b": 0x32, "c": 0x21, "d": 0x23, "e": 0x24, "f": 0x2B,
             "g": 0x34, "h": 0x33, "i": 0x43, "j": 0x3B, "k": 0x42, "l": 0x4B, "m": 0x3A, "n": 0x31,
             "o": 0x44, "p": 0x4D, "q": 0x15, "r": 0x2D, "s": 0x1B, "t": 0x2C, "u": 0x3C, "v": 0x2A,
             "w": 0x1D, "x": 0x22, "y": 0x35, "z": 0x1A}
    for ch in line:                                         # wraps in both modes
        key(codes[ch], ord(ch))
    key(0x5A, 13)
    for n in range(b.rows + 3):                             # scroll past the bottom line
        ch = line[n]
        key(codes[ch], ord(ch)); key(0x5A, 13)
    key(0x1C, ord("a")); key(0x66, 8); key(0x66, 8)         # BS at column 0 stays there

    arg, end = ps2_arg(ev, 300, 12)
    end += 150
    if abs((end + 500) % 1000 - 500) < 80:                  # keep clear of a load meter update
        end += 160
    png = b.path("edit.png")
    text = b.run("edit", end, ["--ps2", arg, "--png", png, "--stats"] + b.dump_args())
    model = TermModel(b.cols, b.rows, chars=len(b.font) // 8)
    for k in keys:
        model.key(k)
    rows, crow, ccol = b.screen_of(b.dumps(text)[-1])
    keep = b.cols - 6                                       # the load meter writes the last 6 columns
    ok = True
    for r, (got, want) in enumerate(zip(rows, model.text())):
        ok &= b.check(got[:keep] == want[:keep], "edit: row %d is %r, expected %r" % (r, got[:keep], want[:keep]))
    ok &= b.check((crow, ccol) == (model.r, model.c), "edit: cursor at %s, expected %s"
                  % ((crow, ccol), (model.r, model.c)))
    try:
        b.check_content(png, b.dumps(text)[-1], "edit frame")
    except Failed as e:
        ok = b.check(False, str(e))
    st = b.stats(text)
    sent = int(re.search(r"ps2: (\d+) bytes", text).group(1))
    b.check(sent == sum(map(len, ev)), "edit: keyboard sent %d of %d bytes" % (sent, sum(map(len, ev))))
    if ok:
        b.note("keyboard and terminal: %d key codes from %d scan code bytes (Shift, Ctrl, Caps Lock, "
               "E0 keys, BS, Enter, Ctrl-L, wrap, %d scrolls) - screen and cursor as modelled"
               % (len(keys), sent, 5))
    if "tim2" in st:
        b.check(b.period - st["tim2"]["longest"] >= 8, "edit: longest line interrupt %d cycles"
                % st["tim2"]["longest"])


def scenario_f1(b):
    t_key = 1100
    off_from, off_to = t_key + 150, t_key + 1800
    png, mid = b.path("f1.png"), b.path("f1-off.png")
    # F1, and "ok" typed while the screen is off (keyboard clock interrupt)
    ps2 = "%d:05,F0,05,%d:44,F0,44,42,F0,42" % (t_key, t_key + 500)
    args = ["--ps2", ps2, "--png", png, "--snap", "%d:%s" % (t_key + 900, mid), "--stats"]
    text = b.run("f1", t_key + 2000 + 4 * b.frame_ms + 150, args + b.dump_args())
    st = b.stats(text)
    b.check(st.get("run") == (b.period, b.period, b.period * b.lines, b.period * b.lines),
            "f1: sync not constant through video_off/video_on: %s" % (st.get("run"),))
    rows, _, _ = b.screen_of(b.dumps(text)[-1])
    m = re.match(r"okfast +(\d+) *$", rows[4])
    if b.check(bool(m), "f1: screen shows %r" % rows[4]):
        on, off = getattr(b, "meter", 0) or 1, int(m.group(1))
        b.check(off > 4 * on, "f1: loop count %d without video, %d with" % (off, on))
        b.note("F1: main loop turns per frame %d with the screen on, %d with video_off (x %.1f)"
               % (on, off, off / on))
    w, h, px = read_png(mid)
    white = bytes([WHITE])
    b.check(not any(white in r for r in px), "f1: pixels on the screen during video_off")
    b.check(all(r[:b.syms["VID_H_SYNC"]] == bytes([SYNC]) * b.syms["VID_H_SYNC"] for r in px),
            "f1: HSync missing during video_off")
    try:
        b.check_content(png, b.dumps(text)[-1], "frame after video_on")
    except Failed as e:
        b.check(False, str(e))
    text = b.run("f1-share", off_to, ["--ps2", ps2, "--stats",
                                      "--stats-from", str(off_from), "--stats-to", str(off_to)])
    st = b.stats(text)
    b.fg_off = st.get("fg")
    b.check(b.fg_off is not None and b.fg_off > 99.0, "f1: foreground share with video_off: %s" % b.fg_off)
    b.note("foreground share of the CPU, video_off: %.2f %% (picture black, sync unchanged)" % b.fg_off)
    k = st.get("kbd")
    if b.check(k is not None and k["entries"] == 66, "f1: keyboard interrupts with video_off: %s" % (k,)):
        b.note("keys typed during video_off arrive: keyboard interrupt longest %d cycles, served up to "
               "%d cycles after the clock edge" % (k["longest"], k["lat_max"]))


def scenario_flash(b):
    ops = [(1100, 0x06, "F2"), (1400, 0x06, "F2"), (1700, 0x04, "F3")]
    want = ["W 3FC0=1234", "W 3FC2=1234", "E 3FC0=FFFF"]
    b.flash = {}
    for variant, extra in (("stall", []), ("nostall", ["--flash-nostall"])):
        args, names = b.dump_args(ops[0][0] - 5), []      # the screen before the first key
        for t, _, _ in ops:
            for k in range(7):
                ts = t + 4 + 5 * k
                names.append((t, b.path("flash-%s-%d-%d.png" % (variant, t, k))))
                args += ["--snap", "%g:%s" % (ts, names[-1][1])] + b.dump_args(ts)
        # (the key is released 60 ms later: scan codes that arrive while the
        # simulator stalls the CPU for the flash are lost, as on the chip)
        ps2 = ",".join("%d:%02X,%d:F0,%02X" % (t, c, t + 60, c) for t, c, _ in ops)
        png = b.path("flash-%s.png" % variant)
        text = b.run("flash-" + variant, 2150, ["--ps2", ps2, "--png", png, "--stats",
                                                 "--dump", "0x3FC0:8@1650", "--dump", "0x3FC0:8"]
                     + args + extra + b.dump_args())
        d = b.dumps(text)
        flash = [x for a, x in d if a == 0x3FC0]
        d = [x for x in d if x[0] != 0x3FC0]
        rows, _, _ = b.screen_of(d[-1])
        got = [r.rstrip() for r in rows[4:7]]
        b.check(got == want, "flash (%s): screen shows %s" % (variant, got))
        b.check(len(flash) == 2 and flash[0] == bytes.fromhex("34123412ffffffff")
                and flash[1] == b"\xff" * 8, "flash (%s): page contents %s"
                % (variant, [x.hex() for x in flash]))
        st = b.stats(text)
        b.check(st.get("run") == (b.period, b.period, b.period * b.lines, b.period * b.lines),
                "flash (%s): sync disturbed: %s" % (variant, st.get("run"),))
        try:
            b.check_content(png, d[-1], "frame after flash (%s)" % variant)
        except Failed as e:
            b.check(False, str(e))
        worst = {}
        for n, (t, name) in enumerate(names):
            # the frame in the snapshot was drawn during the 1..2 frame times
            # before it: compare with every state since before the key
            res = b.examine(name, d[n - n % 7:n + 2])
            w = worst.setdefault(t, dict(dark=0, late=0, garbled=0, stray=0))
            if res["bad"] > sum(w.values()):
                worst[t] = {k: res[k] for k in w}
        desc = "; ".join("%s at %d ms: %d dark, %d late, %d garbled" % (n, t, worst[t]["dark"], worst[t]["late"],
                                                                         worst[t]["garbled"]) for t, _, n in ops)
        b.note("flash, simulator %s: text and flash contents right, sync undisturbed.  Scan lines of the "
               "worst frame around each operation - %s" % ("stalls the CPU while busy" if variant == "stall"
                                                           else "lets the CPU run (--flash-nostall)", desc))
        b.flash[variant] = worst


def scenario_costs(b):
    for label, cost, d in (("2 cycles cheaper", "br_t=1,jump=1", -2), ("2 cycles dearer", "br_t=5,jump=5", 2)):
        name = "costs-" + cost.split(",")[0].replace("=", "")
        png = b.path(name + ".png")
        text = b.run(name, 700, ["--cost", cost, "--png", png, "--stats", "--stats-from", "200"] + b.dump_args())
        st = b.stats(text)
        t2 = st.get("tim2", {})
        try:
            # the picture moves with the cost of the computed jump, and the
            # looped routine's turns get shorter or longer
            lit = b.check_content(png, b.dumps(text)[-1], "taken branches " + label, b.x0 + d, b.gap + d)
            ok = b.check(t2.get("longest", 9999) < b.period, "taken branches %s: longest line interrupt %s cycles"
                         % (label, t2.get("longest")))
            if ok:
                b.note("taken branches %s: all scan lines right, first pixel at %d, longest line interrupt "
                       "%d (margin %d)" % (label, lit, t2["longest"], b.period - t2["longest"]))
        except Failed as e:
            b.check(False, str(e))


SCENARIOS = [("idle", scenario_idle), ("typing", scenario_typing), ("edit", scenario_edit),
             ("f1", scenario_f1), ("flash", scenario_flash), ("costs", scenario_costs)]


def main():
    args = sys.argv[1:]
    here = os.path.dirname(os.path.abspath(__file__))
    emu = os.path.normpath(os.path.join(here, "..", "..", "..", "emu", "ch32emu"))
    nm = "riscv64-linux-gnu-nm"
    verbose = False
    only = None
    bdir = None
    while args:
        a = args.pop(0)
        if a == "--emu":
            emu = args.pop(0)
        elif a == "--nm":
            nm = args.pop(0)
        elif a == "--only":
            only = args.pop(0).split(",")
        elif a == "-v":
            verbose = True
        elif bdir is None:
            bdir = a
        else:
            bdir = None
            break
    if bdir is None:
        print(__doc__ or "usage: simcheck.py BUILD_DIR [--emu PATH] [--nm PROG] [--only a,b] [-v]")
        return 2
    if not os.access(emu, os.X_OK):
        print("simcheck: simulator %s not found (build it in emu/, or pass --emu)" % emu)
        return 2
    b = Build(bdir, emu, nm, verbose)
    print("== %s: %dx%d, %s pixel routine%s ==" % (bdir, b.cols, b.rows, "unrolled" if b.unrolled else "looped",
                                                    "" if b.unrolled else " (%d cells a turn)" % b.cells))
    for name, fn in SCENARIOS:
        if only and name not in only:
            continue
        print("  " + name)
        try:
            fn(b)
        except Failed as e:
            b.check(False, "%s: %s" % (name, e))
    s = b.syms
    print("  summary: flash drivers %d + font %d, image %d; driver RAM %d; line interrupt longest %s of %d "
          "(margin %s); foreground %s %% on, %s %% off"
          % (s["font"], s["font_end"] - s["font"], s["image_end"], s["DRV_RAM_SIZE"],
             getattr(b, "longest", "?"), b.period, getattr(b, "margin", "?"),
             getattr(b, "fg_on", "?"), getattr(b, "fg_off", "?")))
    if b.failures:
        print("FAIL (%s): %d check(s) failed" % (bdir, len(b.failures)))
        return 1
    print("PASS (%s)" % bdir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
