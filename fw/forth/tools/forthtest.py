#!/usr/bin/env python3
# forthtest.py - run a build of RVPC eForth in the project's simulator
#                (emu/ch32emu) and check what it does
#
# Part of RVPC eForth.  GPL-3.0-only, see main.S.
#
# usage: python3 -I tools/forthtest.py BUILD_DIR [--emu PATH] [--nm PROG]
#                     [--stock RV003eForth.bin] [--only NAME,...] [--quick]
#                     [--jobs N] [-v]
#        --only   scenarios to run (basic ram save errors video turnkey
#                 marker title cut cut-ops words see scratch names byaddr
#                 kit code recurse gfx glyph beep list change change-full
#                 change-game arrows stacks paddle blocks trails cave
#                 rows bench);
#                 --quick: basic, save, title, see, scratch, names, byaddr,
#                 kit, code, recurse, gfx, glyph, beep, arrows and one cut
#        -v       show all failed checks of a run, not just the first six
#        ("make test" calls it)
#
# BUILD_DIR holds forth.elf (see the Makefile).  Everything the simulator
# writes goes to BUILD_DIR/test/.  Exit status 0 = all checks passed,
# 1 = at least one failed, 2 = could not run.
#
# How a test works.  A scenario is a list of lines.  Each line is typed on
# the simulated PS/2 keyboard (--keys, with a start time), followed by
# Enter; when the Forth has had time to execute it, the screen buffer and
# the Forth's user area are dumped from RAM (--dump ...@time).  The check:
# the text on the screen, blanks removed, must END with the line and the
# expected output - so a line that was not executed, or whose output is
# different, or that printed anything more, fails.  The keyboard cannot be
# paced by what the Forth does, so every line gets a time allowance
# (generous: a dictionary search takes about 10 ms while the screen is on).
# At the end of a run the flash image and the simulator's flash counters
# are checked: the chain of blocks, blank flash behind it, the number of
# page erases; and that the kernel is as it was built, with a name field
# and a version that tools/imageid.py reads the way the kernel does.
#
# The scenarios marked "both" run twice, with the simulator's two models of
# a busy flash controller (CPU stalled / flash still readable).
#
# names holds the list of the words that have a name; byaddr uses the
# addresses of BUILD_DIR/helpers.txt.
#
# gfx and beep also look at the picture (with the checks of
# ../term/tools/simcheck.py: every scan line of a frame against the screen
# buffer and the font) and at the buzzer pin (--pinlog).  arrows presses
# the cursor keys (raw scan codes, --ps2).  paddle, blocks, trails and cave
# type the games of examples/ in, line by line as a user would, play them
# with the players' keys, letters and cursor keys, and compare screen and
# tones with what should happen; for blocks, which is played by one and by
# two, the test has the game a second time, in Python, and for cave the
# flight of the bat.  All type gamekit.fth in first.  They leave pictures in BUILD_DIR/../manual/ (default build
# only).  Every code from 128 on that a game has on a screen must be one
# of the graphics characters that there are (128 .. 159), one that the
# game is known to draw with (GAME_CODES), and, if it is a user's
# character (144 .. 159), one that has a shape in the flash.  After a
# game's file was typed in, the user's characters must have the shapes
# that ../term/tools/mkgfx.py draws for it (those of cave.fth are drawn
# here: CAVE_BAT, CAVE_ROCK).  glyph tests GLYPH! and
# GLYPH@ with a look at the flash after every step.
# rows types the five files in, in three groups, and lets SEE
# list every colon word of them: none may be longer than three rows of
# the screen.

import argparse
import concurrent.futures
import copy
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import zlib

KEY_MS = 10
HERE = os.path.dirname(os.path.abspath(__file__))


def load_simcheck():
    """The picture checks are those of the drivers' test (../term/tools)."""
    spec = importlib.util.spec_from_file_location(
        "simcheck", os.path.join(HERE, "..", "..", "term", "tools", "simcheck.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


simcheck = load_simcheck()


def load_mkgfx():
    """The generator of the graphics glyphs (../term/tools/mkgfx.py): the
    tests compare the image with what it draws."""
    spec = importlib.util.spec_from_file_location(
        "mkgfx", os.path.join(HERE, "..", "..", "term", "tools", "mkgfx.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mkgfx = load_mkgfx()


def load_imageid():
    """tools/imageid.py: how a programmer reads name and version out of a
    flash image.  The tests hold the kernel against it."""
    spec = importlib.util.spec_from_file_location("imageid", os.path.join(HERE, "imageid.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


imageid = load_imageid()


class Failed(Exception):
    pass


def read_symbols(elf, nm):
    out = subprocess.run([nm, elf], check=True, capture_output=True, text=True).stdout
    syms = {}
    for line in out.splitlines():
        p = line.split()
        if len(p) == 3:
            syms[p[2]] = int(p[0], 16)
    return syms


def png_has_white(path):
    """True if a greyscale PNG written by ch32emu contains a lit pixel."""
    data = open(path, "rb").read()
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
    depth = hdr[8]
    raw = zlib.decompress(idat)
    rowb = 1 + (w * depth + 7) // 8
    top = (1 << depth) - 1
    lit = 0
    for y in range(h):
        r = raw[y * rowb + 1:(y + 1) * rowb]
        if depth == 8:
            lit += r.count(255)
        else:
            for b in r:
                for k in range(8 // depth):
                    if (b >> (8 - depth * (k + 1))) & top == top:
                        lit += 1
    return lit > 0


def squeeze(s):
    return s.replace(" ", "")


class Build:
    def __init__(self, bdir, emu, nm, stock, verbose):
        self.dir = bdir
        self.emu = emu
        self.stock = stock
        self.verbose = verbose
        self.elf = os.path.join(bdir, "forth.elf")
        self.out = os.path.join(bdir, "test")
        os.makedirs(self.out, exist_ok=True)
        s = self.syms = read_symbols(self.elf, nm)
        self.cols, self.rows = s["VID_COLS"], s["VID_ROWS"]
        self.ftop = s["CTOP"] + imageid.NAME    # the first block of saved words
        with open(os.path.join(bdir, "forth.bin"), "rb") as f:
            self.kernel = f.read()              # the image as built: 0 .. CTOP
        # the character shapes: 8 bytes for each code from 32 on; the last
        # 16, the user's characters 144..159, are two flash pages that
        # GLYPH! writes (erased in the image as built)
        self.font = s["font"]
        self.last_glyph = 31 + (s["font_end"] - s["font"]) // 8
        self.uglyph = s["font_end"] - 8 * USER_N
        self.d0 = s["DRV_VARS"] & ~15           # dumps: driver variables, screen,
        self.d1 = s["RMAP"]                     # the Forth's user area, TIB, RAM dictionary
        self.sim = simcheck.Build(bdir, emu, nm, False, name="forth", out="test")
        self.manual = os.path.join(os.path.dirname(os.path.abspath(bdir)), "manual")
        self.default = s["VID_COLS"] == 31 and not self.sim.unrolled


USER_FIRST, USER_N = 144, 16        # the user's characters (GLYPH!)


def glyph_bytes(rows):
    """8 row values as GLYPH! takes them (bit 7 = the leftmost pixel, only
    8 bits count) -> the 8 bytes that the flash holds (bit 0 leftmost)."""
    return bytes(int("{:08b}".format(r & 0xFF)[::-1], 2) for r in rows)


def glyph_rows(data):
    """The reverse: 8 bytes of the table -> the row values of GLYPH@."""
    return [int("{:08b}".format(x)[::-1], 2) for x in data]


def user_glyphs(flash, b):
    """The 128 bytes of the user's characters in a flash image."""
    return flash[b.uglyph:b.uglyph + 8 * USER_N]


def kernel_changed(flash, b):
    """True if the kernel's part of a flash image is not as it was built.
    The two pages of the user's characters are not looked at."""
    k, u = b.kernel, b.uglyph
    return flash[:u] != k[:u] or flash[u + 8 * USER_N:len(k)] != k[u + 8 * USER_N:]


# scan codes of the cursor keys (each follows E0), and the letters that
# gamekit.fth's GKEY makes of their key codes
ARROW_CODES = {"^": 0x75, "<": 0x6B, "_": 0x72, ">": 0x74}
ARROW_LETTERS = {"^": "i", "<": "j", "_": "k", ">": "l"}


# Every run starts with the RAM full of this byte (the kernel clears what
# it uses, but not the stacks), and the RAM is looked at when the run is
# over: what still holds the pattern at the far end of each stack was never
# used.  (name, bytes of data stack unused, bytes of return stack unused,
# overflow on purpose) of every run:
LINE_MAX = 64                       # TIB_SIZE of the kernel: the longest input line
STACK_FILL = 0xA5
STACK_MARKS = []
STACK_MIN = (8, 16)                 # at least so many bytes of each must stay unused


class Session:
    """One simulator run: lines to type, times, expectations."""

    def __init__(self, build, name, nostall=False, strict=True, load=None, to=None):
        self.b = build
        self.name = name + ("-nostall" if nostall else "")
        self.nostall = nostall
        self.strict = strict
        self.load = load            # flash image to start from (a file of another run)
        self.dump_to = build.d1 if to is None else to
        self.pins = False           # True: collect the edges of the buzzer pin
        self.edges = []             # (cycle, level) of PC4
        self.pics = []              # (file, dump numbers, what)
        self.picres = []
        self.key_ms = KEY_MS
        self.args = []
        self.dumps = []
        self.now = 350.0            # the banner is out long before
        self.fast = False
        self.checks = []            # (dump number, expected text or None, what, callback)
        self.ndumps = 0
        self.snaps = []
        self.final = []             # callbacks(result) for the end of the run
        self.failures = []
        self.info = []
        self.deep = False           # True: the run overflows a stack on purpose
        self.stack_free = None      # (data stack, return stack): bytes never used
        self.codes = None           # a set: every code from 128 on that the run has on a
                                    # screen must be in it, be a graphics character, and
                                    # if it is one of the user's, have a shape in flash
        self.codes_seen = set()

    # ---------------------------------------------------------------- script
    def allowance(self, line):
        n = len(line.split())
        return (20 + 5 * n) if self.fast else (45 + 24 * n)

    def keys(self, text, at=None):
        """Type without Enter and without a check (text may hold \\e, \\b ...)."""
        t = self.now if at is None else at
        self.args += ["--keys", "@%.1f:%s" % (t, text)]
        n = len(text.replace("\\\\", "\\").replace("\\e", "e").replace("\\b", "b").replace("\\r", "r"))
        self.now = max(self.now, t + n * self.key_ms)

    def arrow(self, which, at=None):
        """Press and release a cursor key: "^", "<", "_" (down) or ">"."""
        t = self.now if at is None else at
        c = ARROW_CODES[which]
        self.args += ["--ps2", "%.1f:E0,%02X,%.1f:E0,F0,%02X" % (t, c, t + 0.4 * self.key_ms, c)]
        self.now = max(self.now, t + self.key_ms)

    def press(self, text):
        """Type letters and cursor keys (^ < _ >), as they come in text."""
        for ch in text:
            if ch in ARROW_CODES:
                self.arrow(ch)
            else:
                self.keys(ch)

    def dump(self):
        self.dumps.append("0x%X:%d@%.1f" % (self.b.d0, self.dump_to - self.b.d0, self.now))
        self.ndumps += 1
        return self.ndumps - 1

    def t(self, line, out="ok", extra=0, shown=None, check=None, exact=True, blind=False):
        """Type a line and Enter.  The screen must end with the line as it
        shows (shown, default: as typed) followed by out.  check(vars, rows)
        may examine the dump as well and return an error text.  blind: no
        look at the screen after this line.  A colon definition that is
        longer than the input buffer is typed as two lines."""
        if len(line) > LINE_MAX and line.startswith(": "):
            cut = line.rindex(" ", 0, LINE_MAX - 1)
            self.keys(line[:cut].replace("\\", "\\\\") + "\\r")
            self.now += self.allowance(line[:cut])
            self.keys(line[cut + 1:].replace("\\", "\\\\") + "\\r")
        else:
            self.keys(line.replace("\\", "\\\\") + "\\r")
        self.now += self.allowance(line) + extra
        want = None
        if out is not None:
            want = squeeze((line if shown is None else shown) + out)
        if not blind:
            self.checks.append((self.dump(), want, line, check, exact))
        self.now += 5
        if line.split() and line.split()[-1].lower() == "fast":
            self.fast = True
        if line.split() and line.split()[-1].lower() == "slow":
            self.fast = False

    def edit(self, typed, shown, out="ok", extra=0):
        """Type keys that include backspaces (\\b); 'shown' is the line that
        should be left on the screen."""
        self.keys(typed + "\\r")
        self.now += self.allowance(shown) + extra
        self.checks.append((self.dump(), squeeze(shown + out), typed, None, True))
        self.now += 5

    def page(self):
        self.t("page", None)

    def reset(self, boot=350, warm=False, at=None):
        """Power cycle (RAM lost) or warm reset; flash is kept in both."""
        t = self.now if at is None else at
        self.args += ["--warm-reset-at" if warm else "--reset-at", "%.1f" % t]
        self.now = t + boot
        self.fast = False

    def look(self, what, check, wait=0):
        """Dump now and let check(vars, rows) judge."""
        self.now += wait
        self.checks.append((self.dump(), None, what, check, True))
        self.now += 5

    def snap(self, lit, what):
        """A picture of the frame that is complete now must be lit / black."""
        path = os.path.join(self.b.out, "%s-%d.png" % (self.name, len(self.snaps)))
        self.args += ["--snap", "%.1f:%s" % (self.now, path)]
        self.snaps.append((path, lit, what))

    def picture(self, what, moving=False):
        """The frame that is complete now must be what the screen buffer and
        the font call for, scan line by scan line (simcheck.examine).  For a
        screen that is changing, the frame may show any of four states of
        the last 36 ms, cell by cell.  Returns the file name."""
        path = os.path.join(self.b.out, "%s-pic%d.png" % (self.name, len(self.pics)))
        if moving:
            idx = [self.dump()]
            for _ in range(3):
                self.now += 12
                idx.append(self.dump())
        else:
            self.now += 40
            idx = [self.dump()]
        self.args += ["--snap", "%.1f:%s" % (self.now, path)]
        self.pics.append((path, idx, what))
        self.now += 2
        return path

    def simulate(self, cmd, log, mode):
        """Run the simulator; returns (exit status, its report).  With
        self.pins the pin log is read as it comes and only the buzzer's
        edges are kept (it has every pixel in it)."""
        if not self.pins:
            p = subprocess.run(cmd, capture_output=True)
            text = p.stderr.decode("latin-1")
            rc = p.returncode
        else:
            err = log + ".err"
            with open(err, "wb") as ef:
                p = subprocess.Popen(cmd + ["--pinlog", "/dev/stdout"], stdout=subprocess.PIPE, stderr=ef)
                self.edges = []
                for line in p.stdout:
                    if b",PC4," in line:
                        f = line.split(b",")
                        self.edges.append((int(f[0]), int(f[3])))
                rc = p.wait()
            with open(err, "rb") as ef:
                text = ef.read().decode("latin-1")
            os.remove(err)
        with open(log, mode) as f:
            f.write(" ".join(cmd) + "\n" + text)
        return rc, text

    # ------------------------------------------------------------------- run
    def run(self, extra_args=()):
        b = self.b
        flash = os.path.join(b.out, self.name + ".flash")
        ram = os.path.join(b.out, self.name + ".ram")
        # The simulator takes 32 dump requests per run.  A scenario with
        # more is simply run again, from the start, for the next 32 (the
        # simulation is deterministic).  It also takes no more than 128
        # requests of all kinds, and every typed line is one: a run with
        # more than 96 of them gets fewer dumps at a time.
        other = sum(1 for x in self.args + list(extra_args) if x.startswith("--"))
        per = max(1, min(32, 128 - other))
        dumps, part = [], 0
        while True:
            cmd = [b.emu, b.elf, "--ms", "%.0f" % (self.now + 20), "--key-ms", str(self.key_ms),
                   "--stats", "--save-flash", flash, "--ram-fill", str(STACK_FILL),
                   "--save-ram", ram] + self.args + list(extra_args)
            if self.load:
                cmd += ["--load-flash", self.load]
            for d in self.dumps[per * part:per * part + per]:
                cmd += ["--dump", d]
            if self.strict:
                cmd.append("--strict")
            if self.nostall:
                cmd.append("--flash-nostall")
            if part == 0:
                rc, text = self.simulate(cmd, os.path.join(b.out, self.name + ".log"), "w")
                self.text0 = text
            else:
                pins, self.pins = self.pins, False
                rc, text = self.simulate(cmd, os.path.join(b.out, self.name + ".log"), "a")
                self.pins = pins
            if rc != 0:
                tail = [l for l in text.splitlines() if l.startswith("ch32emu:")][-3:]
                self.failures.append("simulator exit status %d: %s" % (rc, " / ".join(tail)))
            dumps += self.parse_dumps(text)
            part += 1
            if per * part >= len(self.dumps) or rc != 0:
                break
        self.runs = part
        if os.path.exists(ram):
            image = open(ram, "rb").read()
            os.remove(ram)
            sy = b.syms

            def unused(lo, hi):
                n = 0
                while lo + n < hi and image[lo + n - sy["RAM_start"]] == STACK_FILL:
                    n += 1
                return n
            self.stack_free = (unused(sy["VTOP"], sy["SPP"]), unused(sy["SPP"], sy["RAM_end"]))
            STACK_MARKS.append((self.name,) + self.stack_free + (self.deep,))
        if len(dumps) < self.ndumps:
            self.failures.append("only %d of %d dumps (run ended early)" % (len(dumps), self.ndumps))
        for num, want, what, check, exact in self.checks:
            if num >= len(dumps):
                break
            v, rows = self.decode(dumps[num])
            if want is not None:
                got = squeeze("".join(rows))
                ok = got.endswith(want) if exact else want in got
                if not ok:
                    self.failures.append("after %r: screen does not end with %r; it shows:\n%s"
                                         % (what, want, self.show(rows)))
                    continue
            if check is not None:
                err = check(v, rows)
                if err:
                    self.failures.append("after %r: %s\n%s" % (what, err, self.show(rows)))
        for path, lit, what in self.snaps:
            if not os.path.exists(path):
                self.failures.append("%s: no picture written" % what)
            elif png_has_white(path) != lit:
                self.failures.append("%s: the picture is %s" % (what, "black" if lit else "not black"))
        # The pictures are held against the character shapes of the image
        # as built, with the user's characters as this run's flash has them
        # in the end.
        sim = b.sim
        if self.pics and os.path.exists(flash):
            with open(flash, "rb") as f:
                ug = user_glyphs(f.read(), b)
            if len(ug) == 8 * USER_N and ug != sim.font[-8 * USER_N:]:
                sim = copy.copy(sim)
                sim.font = sim.font[:-8 * USER_N] + ug
        for path, idx, what in self.pics:
            if idx[-1] >= len(dumps):
                break
            try:
                r = sim.examine(path, [dumps[i] for i in idx])
            except (simcheck.Failed, OSError) as e:
                self.failures.append("%s: %s" % (what, e))
                continue
            self.picres.append(r)
            if r["lit"] == 0:
                self.failures.append("%s: the picture is black" % what)
            elif r["bad"]:
                self.failures.append("%s: %d dark, %d late, %d garbled, %d stray scan lines; first: %s"
                                     % (what, r["dark"], r["late"], r["garbled"], r["stray"], r["first"]))
        self.dumped = dumps
        if self.codes is not None:
            for d in dumps:
                self.codes_seen |= set(ord(ch) for r in self.decode(d)[1] for ch in r if ord(ch) >= 128)
            bad = sorted(c for c in self.codes_seen if c > b.last_glyph or c not in self.codes)
            if bad:
                self.failures.append("the screen showed the codes %s; the graphics characters are 128..%d, and "
                                     "this program should show only %s" % (bad, b.last_glyph, sorted(self.codes)))
        res = Result(text, flash, b)
        if self.codes is not None and res.flash:
            ug = user_glyphs(res.flash, b)
            none = sorted(c for c in self.codes_seen if c >= USER_FIRST and
                          ug[8 * (c - USER_FIRST):8 * (c - USER_FIRST) + 8] == b"\xff" * 8)
            if none:
                self.failures.append("the screen showed the user's characters %s, which have no shape in "
                                     "flash (GLYPH!)" % none)
        for fn in self.final:
            err = fn(res)
            if err:
                self.failures.append(err)
        self.result = res
        return self

    @staticmethod
    def parse_dumps(text):
        out = []
        for line in text.splitlines():
            m = re.match(r"dump 0x([0-9a-f]+)\.\.0x[0-9a-f]+", line)
            if m:
                out.append([int(m.group(1), 16), bytearray()])
                continue
            m = re.match(r"([0-9a-f]{8}): ((?:[0-9a-f]{2} ?| )+)\|", line)
            if m and out:
                out[-1][1] += bytes.fromhex(m.group(2).replace(" ", ""))
        return [(a, bytes(d)) for a, d in out]

    def decode(self, dump):
        addr, data = dump
        s = self.b.syms
        o = s["vid_screen"] - addr
        rows = [data[o + r * self.b.cols:o + (r + 1) * self.b.cols].decode("latin-1")
                for r in range(self.b.rows)]
        v = {}
        for name in ("BOOT", "BASE", "CONTEXT", "CP", "DP", "LAST", "FCP", "FLAST", "FDP", "SLOT"):
            o = s["U_" + name] - addr
            v[name] = int.from_bytes(data[o:o + 4], "little")
        v["row"] = data[s["term_row"] - addr]
        v["col"] = data[s["term_col"] - addr]
        v["mem"] = (addr, data)
        return v, rows

    @staticmethod
    def show(rows):
        return "\n".join("        |%s|" % r for r in rows if r.strip())


class Result:
    def __init__(self, text, flash_path, build):
        self.text = text
        self.b = build
        self.flash = open(flash_path, "rb").read() if os.path.exists(flash_path) else b""
        m = re.search(r"flash: (\d+) half-word programs, (\d+) page programs, (\d+) page erases", text)
        # (the simulator prints no flash line if the flash was never written)
        self.prog16, self.erases = (int(m.group(1)), int(m.group(3))) if m else (0, 0)
        m = re.search(r"flash: (\d+) writes to non-erased cells", text)
        self.nonerased = int(m.group(1)) if m else 0

    def h(self, a):
        return self.flash[a] | self.flash[a + 1] << 8

    def chain(self):
        """Walk the blocks as FSCAN does: list of (address, next, last, dp, boot)."""
        s = self.b.syms
        p, out = self.b.ftop, []
        while p < s["Flash_end"]:
            n = self.h(p)
            if n == 0:                              # a seal: on at the next page
                p = (p | 63) + 1
                continue
            if not (p < n <= s["Flash_end"]) or n & 3:
                break
            out.append((p, n, self.h(p + 2), self.h(p + 4), self.h(p + 6)))
            p = n
        return out, p

    def words(self):
        """Names of the saved words, newest first, following the link fields
        from the last block's 'last'.  Also checks that every link points
        downwards and into flash."""
        s = self.b.syms
        blocks, fcp = self.chain()
        if not blocks:
            return []
        na, names = blocks[-1][2], []
        while na >= s["CTOP"]:
            if na >= fcp:
                raise Failed("name address 0x%04x is behind the last block" % na)
            n = self.flash[na] & 0x1F
            names.append(self.flash[na + 1:na + 1 + n].decode("latin-1"))
            link = self.h(na - 2)
            if link >= na:
                raise Failed("link field at 0x%04x does not point down (0x%04x)" % (na - 2, link))
            na = link
        return names

    def blank_from(self, a):
        return all(b == 0xFF for b in self.flash[a:])

    def ident(self, upto=None):
        """(name, version) as tools/imageid.py reads them; upto: of the
        image as it was when the flash was used up to there (for a run
        that only added blocks)."""
        im = self.flash if upto is None else self.flash[:upto] + b"\xff" * (len(self.flash) - upto)
        crc, a, name, version = imageid.identify(im)
        if a != self.b.syms["CTOP"]:
            raise Failed("imageid.py finds the end of the kernel at %s, it is 0x%04x"
                         % ("0x%04x" % a if a else "no address", self.b.syms["CTOP"]))
        return name, version


# ---------------------------------------------------------------- scenarios
def flash_clean(res):
    """Flash behind the last block is blank, and nothing was written on
    cells that were not erased."""
    blocks, fcp = res.chain()
    if not res.blank_from(fcp):
        return "flash behind the last block (0x%04x) is not blank" % fcp
    if res.nonerased:
        return "%d writes to flash cells that were not erased" % res.nonerased
    try:
        res.words()
        name, version = res.ident()
    except Failed as e:
        return str(e)
    if kernel_changed(res.flash, res.b):
        return "the kernel's part of the flash has changed"
    if name is None:
        return "the name field holds something that is not a name"
    if version != len(blocks):
        return "imageid.py counts %d blocks, the chain has %d" % (version, len(blocks))
    return None


def expect_erases(n):
    def fn(res):
        if res.erases != n:
            return "%s page erases, expected %d" % (res.erases, n)
    return fn


def expect_words(names):
    def fn(res):
        try:
            got = res.words()
        except Failed as e:
            return str(e)
        if [w.lower() for w in got] != [w.lower() for w in names]:
            return "saved words are %r, expected %r" % (got, names)
    return fn


def sc_basic(b, nostall=False):
    """Arithmetic, stack words, number formats, errors, line editing."""
    s = Session(b, "basic")
    s.t("1 2 + .", "3 ok")
    s.t("7 3 - . 6 7 * . -5 abs .", "4 42 5 ok")
    s.t("1 2 swap . . 1 2 over . . .", "1 2 1 2 1 ok")
    s.t("1 2 3 rot . . . 5 dup * .", "1 3 2 25 ok")
    s.t("1 2 2dup . . . . 3 4 2drop depth .", "2 1 2 1 0 ok")
    s.page()
    s.t("3 4 max . 3 4 min . 5 negate .", "4 3 -5 ok")
    s.t("1 2 < . 2 1 < . 2 2 = . 1 2 u< .", "-1 0 -1 -1 ok")
    s.t("hex ff decimal . $10 . %101 .", "255 16 5 ok")
    s.t("2 3 lshift . -16 2 arshift . 6 3 and . 6 3 or . 6 3 xor .", "16 -4 2 7 5 ok")
    s.t("-7 2 /mod . . -7 2 / . -7 2 mod . 7 -2 / .", "-3 -1 -3 -1 -3 ok")
    s.page()
    s.t("100 7 u/mod . . 12345678 100 * .", "14 2 1234567800 ok")
    s.t("1 2 3 .s", "1 2 3 <sp ok", shown="1 2 3 .s")
    s.t("drop drop drop depth . hex 7fffffff decimal .", "0 2147483647 ok")
    s.t("foo", "foo?")
    s.t("drop", "underflow")
    s.t("5 6 + .", "11 ok")
    s.page()
    # backspace: on one line, and back across the right margin
    s.edit("\\b\\b1 3 +x\\b .", "1 3 + .", "4 ok")       # (also: nothing to delete)
    long = "1 1 + 1 + 1 + 1 + 1 + 1 + 1 +"       # 29 characters
    s.edit(long + " 7 8\\b\\b\\b\\b 2 + .", long + " 2 + .", "10 ok")
    s.page()
    full = "1 drop " * 8 + "1  8 + ."                       # 64 characters: the buffer is full,
    s.edit(full + "xyz", full, "9 ok")                      # more is not taken, Enter still ends it
    s.t("page 3 4 at-xy 65 emit", None,
        check=lambda v, rows: None if rows[4][3] == "A" and rows[0].strip() == ""
        else "no A at column 3 of row 4, or the screen was not cleared")
    s.t("1 .", "1 ok")
    s.final.append(expect_erases(0))
    s.final.append(lambda r: None if r.prog16 == 0 else "%d flash writes without SAVE" % r.prog16)
    return s


def define_set(s):
    """A set of words using everything SAVE has to get right."""
    s.t(": sq dup * ;")
    s.t(": cube dup sq * ;")                                # calls a pending word
    s.t(": sgn dup 0< if drop -1 else if 1 else 0 then then ;")
    s.t(": cnt 0 begin 1+ dup 5 = until ;")
    s.t(": wh 0 begin dup 3 < while 1+ repeat ;")
    s.page()
    s.t(": fr 0 4 for i + next ;")
    s.t(": dl 0 5 1 do i + loop ;")
    s.t(": hi2 .\" Hello\" 33 emit ;")
    s.t(": lit16 $fc02 ; : lit32 $8123fc02 ; : neg16 -1022 ;")  # cells that look like RAM tokens
    s.t("42 constant ans variable v1 create arr 8 allot")
    s.page()
    s.t("7 v1 ! 9 arr 4 + !")
    s.t("icreate tb 11 , 22 , $fc04 h,")                    # data in the dictionary
    s.t(": sum2 tb @ tb 4 + @ + ;")
    s.t(": dn 0 10 do i . -4 +loop ; : st $\" abc\" count type ;")
    s.t(": q 0 0 ?do 9 . loop 9 6 do i . 3 = if leave then loop ;")
    s.t(": ab dup 5 > abort\" too big\" . ;")


def use_set(s, v=True, sq=9, cube=27):
    s.page()
    s.t("3 sq . 3 cube . -5 sgn . 0 sgn . 7 sgn .", "%d %d -1 0 1 ok" % (sq, cube))
    s.t("cnt . wh . fr . dl .", "5 3 10 10 ok")
    s.t("hi2", "Hello! ok")
    s.t("hex lit16 . lit32 . decimal neg16 .", "FC02 8123FC02 -1022 ok")
    s.t("ans . sum2 . tb 8 + h@ .", "42 33 64516 ok")
    s.t("dn st 3 q 4 ab", "10 6 2 abc6 4 ok")
    s.t("1 2 6 ab", "too big")
    s.t("depth .", "0 ok")                                  # ABORT" empties the stack
    if v:
        s.t("v1 @ . arr 4 + @ .", "7 9 ok")


def sc_ram(b, nostall=False):
    """Words in RAM: define, run, redefine, errors in definitions, EMPTY."""
    s = Session(b, "ram")
    here0 = {}

    def note(v, rows):
        here0["dp"] = v["DP"]
        here0["cp"] = v["CP"]

    def emptied(v, rows):
        if (v["CP"], v["DP"]) != (here0["cp"], v["FDP"]) or not v["LAST"] == v["FLAST"] == v["CONTEXT"]:
            return "EMPTY did not restore CP, DP, LAST, CONTEXT"

    s.look("start", note)
    s.t(": sq dup * ; : cube dup sq * ;")
    s.t(": sq dup + ;", "change sq ok")                     # a colon word again: it is replaced,
    s.t("3 sq . 3 cube .", "6 18 ok")                       # for cube too
    s.t(": two 2 0 do 3 0 do j . i . loop loop ; two", "0 0 0 1 0 2 1 0 1 1 1 2 ok")
    s.t(": q 0 0 ?do 9 . loop 9 6 do i . 3 = if leave then loop ; 3 q", "6 ok")
    s.t(": dn 0 10 do i . -4 +loop ; dn", "10 6 2 ok")
    s.page()
    s.t(": aft1 3 for aft i . then next ; aft1", "2 1 0 ok")
    s.t(": x1 1 nosuch 2 ;", "nosuch? ok")                      # an error inside a definition:
    s.t("x1", "x1?")                                        # ... the definition is gone
    s.t(": bad then ;", "structure ok")
    s.t("bad", "bad?")
    s.t(": x1 3 ; x1 . dn", "3 10 6 2 ok")                   # and the dictionary is in order
    s.t("empty", "ok", check=emptied)
    s.t("sq", "sq?")
    s.page()
    define_set(s)
    use_set(s)
    s.page()
    s.t("save", "ok", extra=1100)
    s.t("3 cube .", "27 ok")
    s.t(": t1 1 ; variable v9 create a9 20 allot")
    s.t("t1 . 6 v9 ! v9 @ .", "1 6 ok")
    s.t("empty", "ok", check=emptied)
    s.t("t1", "t1?")
    s.t("v9", "v9?")
    s.t("3 cube . 5 sgn . v1 @ .", "27 1 7 ok")             # saved before: still there
    s.t("save", "nothing to save")
    s.t(": t2 [ save ] ;", "compile only")
    s.t("t2", "t2?")
    return s


def sc_save(b, nostall=False):
    """SAVE, run from flash, reset, more rounds."""
    s = Session(b, "save", nostall)
    fcp = {}
    define_set(s)
    use_set(s)
    s.t("save", "ok", extra=1100, check=lambda v, rows: fcp.update(a=v["FCP"], dp=v["DP"]) or (
        None if v["CP"] == b.syms["RDICT"] and v["LAST"] < 0x4000 and v["FDP"] == v["DP"]
        else "after SAVE: CP, LAST or FDP wrong"))
    use_set(s)                                              # now from flash
    s.page()
    s.t("save", "nothing to save")
    s.reset()
    s.look("banner after reset", lambda v, rows: None if "eForth" in rows[1] and
           (v["FCP"], v["DP"]) == (fcp["a"], fcp["dp"]) else "after reset: no banner, or FCP/DP differ")
    use_set(s, v=False)                                     # variables are cleared by a reset
    s.t("v1 @ . 5 v1 ! v1 @ .", "0 5 ok")
    # round 2: new words on top of saved ones; pending words call saved words
    s.page()
    s.t(": p4 sq sq ; : hi3 hi2 hi2 ;")
    s.t("variable v2 3 v2 ! : getv v1 @ v2 @ + ;")
    s.t("2 p4 . hi3 getv .", "16 Hello!Hello! 8 ok")
    s.t("save", "ok", extra=350)
    s.t("2 p4 . hi3 getv .", "16 Hello!Hello! 8 ok")
    # round 3: a redefinition, and a word that uses both
    s.page()
    s.t(": sq 1+ ; : mix 4 sq 4 cube + ;", "change sq ok")
    s.t("mix . save mix .", "25 25 ok", extra=250)          # (cube, saved long ago, calls the new sq)
    s.reset()
    use_set(s, v=False, sq=4, cube=12)
    s.t("2 p4 . hi3 mix . 4 sq .", "4 Hello!Hello! 25 5 ok")   # (p4 is sq sq)
    s.t("here .", None, check=lambda v, rows: None if v["DP"] == v["FDP"] == b.syms["DPP"] + 16
        else "DP after 2 variables and 8 bytes: 0x%x" % v["DP"])
    s.final.append(flash_clean)
    s.final.append(expect_erases(0))
    s.final.append(expect_words(
        ["mix", "sq", "getv", "v2", "hi3", "p4", "ab", "q", "st", "dn", "sum2", "tb", "arr", "v1", "ans", "neg16",
         "lit32", "lit16", "hi2", "dl", "fr", "wh", "cnt", "sgn", "cube", "sq"]))
    s.final.append(lambda r: None if len(r.chain()[0]) == 3 else "expected 3 blocks in flash")
    return s


def sc_errors(b, nostall=False):
    """Dictionary full, data space full, flash full."""
    s = Session(b, "errors", nostall)
    sy = b.syms
    seen = {}
    body = "0 " + "1 + " * 14                               # 88 bytes of tokens
    # f1 (26 bytes), w1 (98) and big (12 + data) leave about 40 bytes
    s.t("fast")
    s.t(": f1 %d for -1 , next ;" % ((sy["RDICT_SIZE"] - 176) // 4 - 1))
    s.t(": w1 " + body + ";")
    s.t("icreate big f1", "ok", check=lambda v, rows: seen.update(cp=v["CP"]) or (
        None if 12 <= sy["RMAP"] - v["CP"] < 90 else "test: %d bytes left" % (sy["RMAP"] - v["CP"])))
    # a colon definition that does not fit any more is taken back, and
    # the rest of its text is skipped: on the same line (the ok is for the
    # line's end) ...
    s.t(": w2 " + body + ";", "RAM full ok")
    s.t("w2", "w2?", check=lambda v, rows: None if v["CP"] == seen["cp"] and v["LAST"] == v["CONTEXT"]
        else "the unfinished word was not taken out")
    s.t("w1 . big h@ .", "14 65535 ok")
    s.page()
    # ... and on the lines that follow, up to its ";": nothing of it is
    # executed (the store would hit the kernel's variables)
    s.t(": w4 " + body, "RAM full")
    s.t("1 2 3 0 base ! depth . words", "")
    s.t("w1 . ; depth . w1 .", "0 14 ok", check=lambda v, rows: None if v["BASE"] == 10 else "BASE changed")
    s.t(": w5 1 nope", "nope?")                              # the same after another error;
    s.t("2 0 base !", "")
    s.t(": w6 5 ; w6 . depth .", "5 0 ok")                   # a new definition ends the skipping too
    s.page()
    s.t("icreate big2 f1", "RAM full")                       # runs out while a RAM word runs
    s.t(": w3 ;", "RAM full ok")
    s.t("w1 .", "14 ok")
    # data space
    free = sy["VAR_SIZE"] - sy["PAD_GAP"]
    s.t("empty create buf %d allot here ." % (free - 4), None)
    s.t("variable vv 8 vv ! vv @ .", "8 ok", check=lambda v, rows: seen.update(dp=v["DP"]))
    s.t("variable vw", "data full")
    s.t("vw", "vw?")
    s.t("1 allot", "data full", check=lambda v, rows: None if v["DP"] == seen["dp"] else "DP moved")
    s.t("empty", "ok", check=lambda v, rows: None if v["DP"] == sy["DPP"] else "EMPTY: DP not back")
    # flash: full blocks until one does not fit
    s.page()
    # (the call table has the slot of f1 and a free one: 4 bytes)
    s.t(": f1 %d for -1 , next ;" % ((sy["RDICT_SIZE"] - 16) // 4 - 1))
    s.t("save", "ok", extra=60)
    block = 8 + sy["RDICT_SIZE"] - 4                        # a block that fills the RAM dictionary
    room = sy["Flash_end"] - b.ftop - 8 - 30                 # after f1's block
    n = 0
    while room >= block:
        n += 1
        if n % 5 == 0:
            s.page()
        s.t("icreate t%02d f1 save" % n, "ok", extra=45)
        room -= block
    s.t("icreate t99 f1 save", "flash full", extra=45,
        check=lambda v, rows: seen.update(fcp=v["FCP"]))
    s.t("t99 h@ . t01 h@ .", "65535 65535 ok")              # still pending / saved
    s.t("empty : last1 77 ; save last1 .", "77 ok", extra=60)
    s.reset()
    s.t("fast t01 h@ . t%02d h@ . last1 ." % n, "65535 65535 77 ok")
    s.t("t99", "t99?")
    s.final.append(flash_clean)
    s.final.append(expect_erases(0))
    s.final.append(lambda r: None if len(r.chain()[0]) == n + 2 else
                   "expected %d blocks in flash, found %d" % (n + 2, len(r.chain()[0])))
    return s


def sc_video(b, nostall=False):
    """FAST and SLOW; the keyboard with the screen off."""
    s = Session(b, "video")
    s.t("1 2 + .", "3 ok")
    s.snap(True, "before FAST")
    s.t("fast")
    s.now += 40
    s.snap(False, "after FAST")
    s.t("3 4 + .", "7 ok")                                   # typed with the screen off
    s.t(": t 5 0 do i . loop ; t", "0 1 2 3 4 ok")
    s.t("slow")
    s.now += 60
    s.snap(True, "after SLOW")
    s.t("t", "0 1 2 3 4 ok")
    s.t("fast : u 1 ; save slow", "ok", extra=120)           # SAVE leaves the screen as it was:
    s.now += 60
    s.snap(True, "after FAST SAVE SLOW")
    s.t(": u2 2 ; save", "ok", extra=150)                    # ... on
    s.now += 60
    s.snap(True, "after SAVE with the screen on")
    s.t("fast : u3 3 ; save", "ok", extra=150)               # ... and off
    s.now += 40
    s.snap(False, "after SAVE with the screen off")
    s.t("slow u u2 u3 + + .", "6 ok")
    s.final.append(flash_clean)
    return s


def sc_turnkey(b, nostall=False):
    """APP!, the turnkey word at reset, Esc, FACTORY-RESET."""
    s = Session(b, "turnkey", nostall)
    sy = b.syms
    seen = {}
    s.t(": app .\" APP-RUNS\" cr ;")
    s.t("' app app!", "save first")
    s.t("save ' app app!", "ok", extra=200, check=lambda v, rows: None
        if v["BOOT"] == v["FLAST"] + 6 else "'BOOT is not the word app")
    s.reset(boot=1500)                                      # the turnkey waits a second for Esc
    s.look("turnkey after reset", lambda v, rows: None
           if rows[0].startswith("APP-RUNS") and not any("eForth" in r for r in rows)
           else "the turnkey word did not run (or the banner was shown)")
    s.t("1 2 + .", "3 ok")
    s.t(": more 5 ; save more .", "5 ok", extra=150)         # the vector survives further blocks
    s.reset(boot=1500, warm=True)
    s.look("turnkey after warm reset", lambda v, rows: None
           if rows[0].startswith("APP-RUNS") else "the turnkey word did not run")
    t0 = s.now
    s.reset(boot=1500)
    s.keys("\\e", at=t0 + 400)                               # Esc: not this time
    s.look("Esc at reset", lambda v, rows: None
           if not any("APP-RUNS" in r for r in rows) and "eForth" in rows[1]
           else "Esc did not keep the turnkey word from running")
    s.t("app more .", "APP-RUNS 5 ok", check=lambda v, rows: seen.update(fcp=v["FCP"]))
    s.t("' hi app!", "ok", extra=40)
    s.reset()
    s.look("banner again", lambda v, rows: None if "eForth" in rows[1] else "no banner")
    s.t("more .", "5 ok", check=lambda v, rows: seen.update(fcp=v["FCP"]))
    s.t("factory-reset", None, extra=600)
    s.look("after FACTORY-RESET", lambda v, rows: None
           if "eForth" in rows[1] and v["FCP"] == b.ftop and v["LAST"] == sy["KLAST"]
           else "FACTORY-RESET: no banner, or saved words still there")
    s.t("app", "app?")
    s.t(": anew 8 ; save anew .", "8 ok", extra=100)

    def erases(res):
        pages = (seen["fcp"] - sy["CTOP"] + 63) // 64
        if res.erases != pages:
            return "FACTORY-RESET: %s page erases, expected %d (the pages that were in use)" % (
                res.erases, pages)
    s.final.append(erases)
    s.final.append(flash_clean)
    s.final.append(expect_words(["anew"]))
    return s


def sc_marker(b, nostall=False):
    """MARKER: forget saved words, block by block."""
    s = Session(b, "marker", nostall)
    sy = b.syms
    seen = {}
    s.t(": keep 11 ; variable kv save", "ok", extra=120,
        check=lambda v, rows: seen.update(fcp=v["FCP"], dp=v["DP"]))
    s.t(": x 1 ; marker m1", "save first")
    s.t("empty marker m1 : a1 21 ; variable av : a2 a1 a1 + ;")
    # (MARKER has given up the rest of the page that the flash was used to)
    up = lambda a: (a + 63) & ~63
    s.t("a2 . m1 a2", "42 a2?", check=lambda v, rows: None          # a pending marker = EMPTY
        if (v["FCP"], v["DP"], v["CP"]) == (up(seen["fcp"]), seen["dp"], sy["RDICT"]) else "pending marker")
    s.t("m1", "m1?")
    s.t("marker m1 : a1 21 ; variable av : a2 a1 a1 + ;")
    s.t("save : b1 a2 1+ ; save b1 .", "43 ok", extra=400)
    s.t(": pend 9 ; marker m2", "save first")
    s.page()
    s.t("save marker m2 : c1 b1 1+ ; save c1 .", "44 ok", extra=300)
    s.t("m2", "ok", extra=150)
    s.t("c1", "c1?")
    s.t("b1 . : c2 55 ; c2 .", "43 55 ok")
    s.t("m1", "ok", extra=250, check=lambda v, rows: None            # c2 was pending: gone too
        if (v["FCP"], v["DP"], v["CP"]) == (up(seen["fcp"]), seen["dp"], sy["RDICT"])
        else "after the marker: FCP, DP or CP are not what they were before it")
    s.page()
    s.t("c2", "c2?")
    s.t("a2", "a2?")
    s.t("keep . 3 kv ! kv @ .", "11 3 ok")
    s.t(": n1 keep 1+ ; save n1 .", "12 ok", extra=100)
    s.reset()
    s.t("n1 . keep .", "12 11 ok")
    s.t("m1", "m1?")
    s.final.append(flash_clean)
    s.final.append(expect_words(["n1", "kv", "keep"]))
    s.final.append(lambda r: None if 0 < r.erases <= 8 else "%s page erases for two markers" % r.erases)
    return s


class Stages(Session):
    """Sessions run one after the other.  Each starts, from power on, with
    the flash that the one before has left; so the flash can be looked at
    after every step (the final checks of each stage)."""

    def __init__(self, build, name, nostall=False):
        Session.__init__(self, build, name, nostall)
        self.stages = []

    def stage(self):
        load = os.path.join(self.b.out, self.stages[-1].name + ".flash") if self.stages else None
        s = Session(self.b, "%s%d" % (self.name.split("-")[0], len(self.stages)), self.nostall, load=load)
        self.stages.append(s)
        return s

    def run(self, extra_args=()):
        for k, x in enumerate(self.stages):
            x.run()
            self.failures += ["(stage %d) %s" % (k, f) for f in x.failures]
            self.checks += x.checks
            self.now += x.now
            self.result = x.result
            if x.failures:
                break
        return self


def sc_title(b, nostall=False):
    """The name and the version of the program in flash, read the way a
    programmer reads them (tools/imageid.py): the mark below CTOP, TITLE,
    a name can be given once, it stays through resets, SAVE, APP! and a
    marker, every block is one version more, FACTORY-RESET takes the name
    away; EMPTY does not touch the flash."""
    sy = b.syms
    ctop, ftop = sy["CTOP"], b.ftop
    blank = b.kernel + b"\xff" * (sy["Flash_end"] - len(b.kernel))
    c = Stages(b, "title", nostall)

    # the image as built
    try:
        with open(os.path.join(b.dir, "forth-16k.bin"), "rb") as f:
            built = f.read()
    except OSError as e:
        built = b""
        c.failures.append("forth-16k.bin: %s" % e)
    if len(b.kernel) != ctop or ctop & 63 or b.kernel[-4:] != imageid.MAGIC:
        c.failures.append("the kernel does not end with %r at CTOP - 4" % imageid.MAGIC)
    if built != blank:
        c.failures.append("forth-16k.bin is not the kernel and blank flash behind it")
    if imageid.identify(built)[1:] != (ctop, "", 0) or imageid.identify(b.kernel)[1:] != (ctop, "", 0):
        c.failures.append("imageid.py: a fresh image should have CTOP 0x%04x, no name and version 0; it has %r"
                          % (ctop, imageid.identify(built)[1:]))
    if imageid.identify(built[:ctop - 1] + b"0" + built[ctop:])[1] is not None:
        c.failures.append("imageid.py takes an image without the mark for one of this Forth")

    def named(name, version):
        def fn(res):
            try:
                got = res.ident()
            except Failed as e:
                return str(e)
            if got != (name, version):
                return "name and version are %r, expected %r" % (got, (name, version))
            want = name.encode("ascii").ljust(imageid.NAME, b"\xff")
            if res.flash[ctop:ftop] != want:
                return "the name field holds %r" % res.flash[ctop:ftop]
            if kernel_changed(res.flash, b):
                return "the kernel's part of the flash has changed"
        return fn

    def same(as_, what):
        """Nothing was written: the flash is that of another stage (or a
        given image)."""
        def fn(res):
            if res.prog16 or res.erases:
                return "%s: %d flash writes, %d page erases" % (what, res.prog16, res.erases)
            if res.flash != (as_ if isinstance(as_, bytes) else as_.result.flash):
                return "%s: the flash has changed" % what
        return fn

    def banner(s, what):
        s.look(what, lambda v, rows: None if "eForth" in rows[1] and v["FCP"] == ftop
               and v["LAST"] == sy["KLAST"] else "%s: no banner, or saved words" % what)

    # 0: a fresh chip.  TITLE without a name does nothing.
    s = c.stage()
    banner(s, "a fresh chip")
    s.t("title", "ok", extra=60)
    s.t("1 2 + .", "3 ok")
    s.final += [named("", 0), same(blank, "TITLE without a name")]

    # 1: a name can be given after a SAVE too; HERE is odd meanwhile
    s = c.stage()
    s.t(": w1 1 ; save", "ok", extra=100)
    s.t("1 allot here 1 and .", "1 ok")
    s.t("title Kit+1", "ok", extra=80)
    s.now += 60
    s.snap(True, "after TITLE")
    s.t("-1 allot w1 . depth .", "1 0 ok")
    s.final += [named("Kit+1", 1), flash_clean, expect_erases(0)]
    first = s

    # 2: once only.  The name that is there is shown, nothing is written.
    s = c.stage()
    s.t("title other", "Kit+1 is set")
    s.t("depth .", "0 ok")
    s.t("title", "Kit+1 is set")
    s.t(": t2 title ; t2 zz", "Kit+1 is set")
    s.t("empty w1 .", "1 ok")
    s.reset()
    s.t("title x", "Kit+1 is set")
    s.final += [named("Kit+1", 1), same(first, "a second TITLE")]

    # 3: every SAVE and every APP! is one version more
    s = c.stage()
    ends = []
    note = lambda v, rows: ends.append(v["FCP"])
    s.t(": w2 w1 1+ ; save", "ok", extra=100, check=note)
    s.t(": w3 3 ; save", "ok", extra=100, check=note)
    s.t("' w3 app!", "ok", extra=60, check=note)
    s.t("' hi app!", "ok", extra=60, check=note)
    s.t("w2 . w3 .", "2 3 ok")

    def versions(res):
        try:
            got = [res.ident(upto=a) for a in ends]
        except Failed as e:
            return str(e)
        if got != [("Kit+1", 2 + k) for k in range(4)]:
            return "name and version after SAVE, SAVE, APP!, APP! are %r" % got
    s.final += [versions, named("Kit+1", 5), flash_clean, expect_erases(0)]

    # 4, 5: a marker takes versions back, the name stays
    s = c.stage()
    s.t("marker m1", "ok", extra=60)
    s.t(": w4 4 ; save", "ok", extra=100)
    s.t(": w5 w4 1+ ; save w5 .", "5 ok", extra=100)
    s.final += [named("Kit+1", 7), flash_clean]
    s = c.stage()
    s.t("m1", "ok", extra=250)
    s.t("w4", "w4?")
    s.t("w3 . w2 .", "3 2 ok")
    s.final += [named("Kit+1", 5), flash_clean,
                lambda r: None if r.erases else "the marker erased no page"]
    forgot = s

    # 6: EMPTY forgets what is in RAM; the flash is not its business
    s = c.stage()
    s.t(": tmp 9 ; tmp . empty", "9 ok")
    s.t("tmp", "tmp?")
    s.t("w3 .", "3 ok")
    s.final += [named("Kit+1", 5), same(forgot, "EMPTY")]

    # 7: FACTORY-RESET takes the name with the words
    s = c.stage()
    s.t("factory-reset", None, extra=600)
    banner(s, "after FACTORY-RESET")
    s.t("w1", "w1?")
    s.final += [named("", 0), lambda r: None if r.flash == blank else "the flash is not as built"]

    # 8, 9: 16 characters; and a marker as the first thing saved: its
    # block is not the name's page, forgetting it leaves the name
    long = "ABCDEFGHIJKLMNOP"
    s = c.stage()
    s.t("title " + long, "ok", extra=100)
    s.t("marker m0", "ok", extra=60, check=lambda v, rows: None if v["FCP"] == ctop + 64
        else "after MARKER the next block should begin the page behind the name's")
    s.t(": x1 1 ; save x1 .", "1 ok", extra=100)
    s.final += [named(long, 1), flash_clean, expect_erases(0),
                lambda r: None if r.chain()[0][0][0] == ctop + 64 and r.h(ftop) == 0
                else "the marker's block is not at CTOP + 64 behind a seal"]
    s = c.stage()
    s.t("m0", "ok", extra=200)
    s.t("x1", "x1?")
    s.t("title zz", long + " is set")
    s.final += [named(long, 0), flash_clean, expect_erases(1),
                lambda r: None if r.h(ftop) == 0 and r.blank_from(ftop + 2) else "more than name and seal left"]

    # 10: a longer name is cut to 16
    s = c.stage()
    s.t("factory-reset", None, extra=600)
    banner(s, "after FACTORY-RESET")
    s.t("title " + long + "QRS", "ok", extra=100)
    s.t("depth .", "0 ok")
    s.final += [named(long, 0), expect_erases(1),
                lambda r: None if r.blank_from(ftop) else "more than the name was written"]

    # 11: one character
    s = c.stage()
    s.t("factory-reset", None, extra=600)
    banner(s, "after FACTORY-RESET")
    s.t("title x", "ok", extra=60)
    s.t("title y", "x is set")
    s.t(": a1 1 ; save a1 .", "1 ok", extra=100)
    s.final += [named("x", 1), flash_clean, expect_erases(1)]
    return c


def sc_cut(b, nostall=False, quick=False):
    """A SAVE cut short by a power failure, at many different moments
    (while the words are programmed, while the header is written, after
    it): the next start cleans up, and either all of the SAVE is there or
    nothing of it."""
    out = []
    sy = b.syms
    body = "0 " + "1 + " * 14
    for cut in ([150] if quick else list(range(25, 420, 9))):
        s = Session(b, "cut%03d" % cut, nostall)
        seen = {}
        s.t(": keep 11 ; save", "ok", extra=100, check=lambda v, rows, seen=seen: seen.update(last=v["FLAST"]))
        s.t(": l1 " + body + ";")
        s.t(": l2 " + body + ";")
        s.keys("save\\r")
        s.reset(at=s.now + cut, boot=700)

        def after(v, rows, seen=seen):
            # (not FCP: that moves too when the cleanup seals a page)
            seen["done"] = v["FLAST"] != seen["last"]
            if "eForth" not in rows[1]:
                return "no banner"
            if not seen["done"] and v["LAST"] != v["FLAST"]:
                return "LAST"
        s.look("after the cut", after)
        s.t("keep .", "11 ok")
        s.t("l1 l2 + .", None, check=lambda v, rows, seen=seen: None
            if squeeze("".join(rows)).endswith("l1l2+.28ok" if seen["done"] else "l1l2+.l1?")
            else "the cut SAVE is neither there nor gone")
        s.t(": l3 keep 1+ ; save l3 .", "12 ok", extra=100)
        s.reset()
        s.t("l3 . keep .", "12 11 ok")
        s.final.append(flash_clean)
        s.final.append(lambda r, seen=seen: expect_words(
            ["l3", "l2", "l1", "keep"] if seen.get("done") else ["l3", "keep"])(r))
        s.final.append(lambda r, seen=seen: None if seen.get("done") or 0 <= r.erases <= 5 else
                       "%s page erases to clean up after the cut SAVE (expected 0..5)" % r.erases)
        s.final.append(lambda r, seen=seen: None if not seen.get("done") or r.erases == 0 else
                       "%s page erases although the SAVE was complete" % r.erases)
        out.append(s)
    return out


class Cuts(Session):
    """Power failures by the count of flash operations.  make(name, n,
    tail) gives the session: n None for a run without a cut, else the
    run in which the power goes after operation n; tail False: the run
    ends with the part that is to be cut (it tells how many operations
    there are).  first(name) is a session that ends before that part
    (None: the part begins with the session's first power cycle).  After
    every cut the flash up to kept(result of the first run) must be as it
    was: no block that was good before is touched."""

    def __init__(self, build, name, make, first=None, kept=None, nostall=False):
        Session.__init__(self, build, name, nostall)
        self.make, self.first, self.kept = make, first, kept

    def take(self, x, what):
        self.failures += ["(%s) %s" % (what, f) for f in x.failures]
        self.checks += x.checks
        self.now += x.now
        self.result = x.result
        return not x.failures

    def run(self, extra_args=()):
        whole = self.make(self.name + "-all", None, True)
        whole.run()
        if not self.take(whole, "without a cut"):
            return self
        part = self.make(self.name + "-part", None, False)
        part.run()
        if not self.take(part, "the part to cut"):
            return self
        if self.first is None:
            m = re.search(r"power-cycle reset at .* (\d+) flash operations so far", part.text0)
            if not m:
                self.failures.append("no power cycle in the run without a cut")
                return self
            n0 = int(m.group(1))
        else:
            before = self.first(self.name + "-before")
            before.run()
            if not self.take(before, "the part before"):
                return self
            n0 = before.result.prog16 + before.result.erases
        n1 = part.result.prog16 + part.result.erases
        keep = self.kept(whole.result) if self.kept else self.b.syms["CTOP"]
        good = whole.result.flash[:keep]
        runs = []
        for n in range(n0 + 1, n1 + 1):
            s = self.make("%s-%d" % (self.name, n), n, True)
            s.args += ["--flash-cut", str(n)]
            runs.append((n, s))
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda x: x[1].run(), runs))
        for n, s in runs:
            if "flash operation %d done: power cut" % n not in s.text0:
                s.failures.append("the power was not cut")
            elif s.result.flash[:keep] != good:
                s.failures.append("flash below 0x%04x, where the good blocks are, has changed" % keep)
            self.take(s, "power cut after flash operation %d" % n)
        self.info.append("%s: flash operations %d to %d, the power cut after each of them in turn"
                         % (self.name, n0 + 1, n1))
        if n1 - n0 < 2:
            self.failures.append("only %d flash operation(s) to cut" % (n1 - n0))
        return self


def sc_cut_ops(b, nostall=False):
    """The power fails after each single flash operation of a marker that
    takes saved words away, and of the cleanup after a SAVE that was cut:
    the next start puts the flash in order, the blocks before are as they
    were, and work goes on."""
    sy = b.syms
    body = "0 " + "1 + " * 14
    seen = {}

    def tail(s, gone, new):
        """After the last start: the old word is there, the others are
        not, a new SAVE works."""
        s.look("after the cut", lambda v, rows: None if "eForth" in rows[1] or s.whole else "no banner")
        s.page()
        s.t("keep .", "11 ok")
        for w in gone:
            s.t(w, w + "?")
        s.t(": %s keep 1+ ; save %s ." % (new, new), "12 ok", extra=150)
        s.reset()
        s.t("%s . keep ." % new, "12 11 ok")
        s.final.append(flash_clean)
        s.final.append(expect_words([new, "keep"]))

    def marker(name, n, end=True, upto=False):
        s = Session(b, name, nostall)
        s.whole = n is None
        s.t(": keep 11 ; save", "ok", extra=150)
        s.t("marker m1")
        s.t(": l1 " + body + ";")
        s.t(": l2 " + body + ";")
        s.t("save : l3 l1 l2 + ; save l3 .", "28 ok", extra=900)
        if upto:
            return s
        s.keys("m1\\r")
        s.now += 1300                               # the erases, and a start if the power went
        if end:
            tail(s, ["l1", "l3", "m1"], "n1")
        return s

    def cleanup(name, n, end=True):
        s = Session(b, name, nostall)
        s.whole = False
        s.t(": keep 11 ; save", "ok", extra=150)
        s.t(": l1 " + body + ";")
        s.t(": l2 " + body + ";")
        s.t(": l3 " + body + ";")
        s.keys("save\\r")
        s.reset(at=s.now + 400, boot=700)           # in the middle of the words
        s.now += 800                                # the cleanup, and one more start
        if end:
            tail(s, ["l1", "l3"], "n1")
        return s

    kept = lambda res: res.chain()[0][0][1]         # the end of the block of keep
    return [Cuts(b, "cut-marker", marker, first=lambda name: marker(name, None, upto=True), kept=kept,
                 nostall=nostall),
            Cuts(b, "cut-cleanup", cleanup, kept=kept, nostall=nostall)]


# What a listing shows at the start of the bottom row while it waits for a
# key because the screen is full: an arrow down, character 127 (sc_gfx
# checks that the font has it there).
MORE = chr(127)


def sc_words(b, nostall=False):
    """WORDS and DUMP on the narrow screen."""
    s = Session(b, "words")
    n = b.syms["DUMP_COLS"]

    def full(v, rows):
        if not all(r.startswith(" ") and r.strip() and r[-1] == " " for r in rows[1:b.rows - 1]):
            return "WORDS: a name was split at the margin, or the page is not full"
        if rows[0].strip() != "words" or rows[b.rows - 1].rstrip() != MORE or v["row"] != b.rows - 1:
            return "WORDS did not stop when the screen was full, with an arrow in the bottom row"
        if not rows[1].startswith(" zz COLD"):
            return "WORDS does not start with the newest word"
    def dumped(v, rows):
        lines = [r for r in rows if re.match(r" *[0-9A-F]{1,4}(  ?[0-9A-F]{1,2}){%d}( ok)? *$" % n, r)]
        if len(lines) != 8 or not re.match(r" *[0-9A-F]{3,4} 78 56 34 12 ", lines[0]):
            return "DUMP: expected 8 lines of %d bytes, the first with 78 56 34 12" % n
    s.t(": zz ;")
    s.page()
    s.t("words", None, extra=300, check=full)
    s.keys("x")
    # (the second page is the last one in some builds: then there is no
    # arrow, but an ok)
    s.look("WORDS, second page", lambda v, rows: None if v["row"] == b.rows - 1 and "zz" not in rows[1] and
           MORE not in "".join(rows[:b.rows - 1]) and
           (rows[b.rows - 1].rstrip() == MORE or rows[b.rows - 2].strip() == "ok" and not rows[b.rows - 1].strip())
           else "no second page, or the arrow of the first one is still there", wait=300)
    s.keys("\\e")
    s.t("1 .", "1 ok", extra=100)                            # Esc ended the listing
    s.page()
    s.t("variable dv hex 12345678 dv ! dv dump decimal", None, extra=300, check=dumped)
    return s


# ---------------------------------------------------------------------- SEE
def see_text(rows):
    """The text that SEE printed, from a screen that shows "see name" in
    one of its rows: the rows behind it joined as the words were printed (a row that is
    full to the last column was wrapped by the terminal, inside a string),
    without the " ok" of the interpreter."""
    out = ""
    first = next((i for i, r in enumerate(rows) if r.startswith("see ")), 0)
    for r in rows[first + 1:]:
        if not r.strip():
            break
        out += r if r[-1] != " " else r.rstrip() + " "
    out = out.strip()
    if out.endswith(" ok"):
        out = out[:-3].rstrip()
    return out


def see_lines(text, width=76):
    """Text of SEE cut into lines that can be typed: at blanks, but not
    inside a string."""
    words, cur, instr = [], "", False
    for w in text.split(" "):
        if instr:
            cur += " " + w
            if w.endswith('"'):
                instr = False
                words.append(cur)
            continue
        if w in ('."', '$"', 'ABORT"'):
            cur, instr = w, True
            continue
        words.append(w)
    lines, line = [], ""
    for w in words:
        if line and len(line) + 1 + len(w) > width:
            lines.append(line)
            line = w
        else:
            line = (line + " " + w) if line else w
    if line:
        lines.append(line)
    return lines


class RamDict:
    """The RAM dictionary out of a dump: the words, and their colon lists
    taken apart the way SEE does it."""

    def __init__(self, b, v):
        self.b = b
        self.base, self.data = v["mem"]
        sy = b.syms
        self.kinds = {}
        for k, name in enumerate(("DOLITU DOLIT DOLIT32 DOTQP STRQP ABORQ QBRAN BRAN QBRANW BRANE "
                                  "BRANR BRANA DONXT DOLOOP DOPLOOP DODO DOQDO").split(), 1):
            self.kinds[sy[name]] = k
        self.words = {}
        na, end = v["LAST"], v["CP"]
        while na >= sy["RDICT"]:
            n = self.byte(na) & 0x1F
            name = self.data[na + 1 - self.base:na + 1 + n - self.base].decode("latin-1")
            ca = ((na + 1 + n + 1) & ~1) + (2 if self.byte(na) & 0x20 else 0)   # (the cell of its slot)
            self.words.setdefault(name, (ca, end))
            end = na - 2
            link = self.half(na - 2)
            na = link - 0x10000 + sy["RAM_end"] if link & 0x8000 else link
        self.cp = v["CP"]

    def byte(self, a):
        return self.data[a - self.base]

    def half(self, a):
        return self.byte(a) | self.byte(a + 1) << 8

    def body(self, name):
        """The word as a list that does not depend on where it stands:
        branch targets are counted from its start."""
        ca, end = self.words[name]
        out, a = [self.half(ca)], ca + 2
        while a < end:
            t = self.half(a)
            a += 2
            k = self.kinds.get(t, 0)
            if k == 0:
                out.append(("word", t))
            elif k <= 2:
                out.append(("lit", k, self.half(a)))
                a += 2
            elif k == 3:
                out.append(("lit", k, self.half(a) | self.half(a + 2) << 16))
                a += 4
            elif k <= 6:
                n = self.byte(a)
                out.append(("str", k, bytes(self.data[a - self.base:a + 1 + n - self.base])))
                a = (a + 1 + n + 1) & ~1
            else:
                x = self.half(a)
                x = x - 0x10000 + self.b.syms["RAM_end"] if x & 0x8000 else x
                out.append(("branch", k, x - ca))
                a += 2
        return out


SEE_SQ = ": sq dup * ;"
SEE_GROUPS = [
    [("t1", ": t1 dup 0< if drop -1 else if 1 else 0 then then ;",
      ": t1 DUP 0< IF DROP -1 ELSE IF 1 ELSE 0 THEN THEN ;"),
     ("t2", ": t2 0 begin 1+ dup 5 = until begin dup while 1- repeat ;",
      ": t2 0 BEGIN 1+ DUP 5 = UNTIL BEGIN DUP WHILE 1- REPEAT ;"),
     ("t3", ": t3 4 for i . next 3 for aft i . then next ;",
      ": t3 4 FOR I . NEXT 3 FOR AFT I . THEN NEXT ;"),
     ("t4", ": t4 5 0 do i . loop 9 6 ?do i . 3 +loop ;",
      ": t4 5 0 DO I . LOOP 9 6 ?DO I . 3 +LOOP ;")],
    [("t5", ": t5 10 0 do i 5 = if leave then i 2 mod if i . else i sq . then loop ;",
      ": t5 10 0 DO I 5 = IF LEAVE THEN I 2 MOD IF I . ELSE I sq . THEN LOOP ;"),
     ("t6", ": t6 begin key dup 27 = if drop exit then emit again ;",
      ": t6 BEGIN KEY DUP 27 = IF DROP EXIT THEN EMIT AGAIN ;"),
     ("t7", ": t7 $fc02 $8123fc02 -1022 100000 0 ;",
      ": t7 64514 -2128348158 -1022 100000 0 ;"),
     ("t8", ': t8 ." hi there" $" abc" count type 1 abort" boom" ;',
      ': t8 ." hi there" $" abc" COUNT TYPE 1 ABORT" boom" ;')],
    [("t9", ": t9 begin dup while dup 1 and while 1- repeat 7 . then drop ;",
      ": t9 BEGIN DUP WHILE DUP 1 AND WHILE 1- REPEAT 7 . THEN DROP ;"),
     ("t10", ": t10 3 for i 2 = while i . next 1 . else 2 . then ;",
      ": t10 3 FOR I 2 = WHILE I . NEXT 1 . ELSE 2 . THEN ;"),
     ("t11", ": t11 2 0 do 3 0 do j i + . loop loop begin begin 1 until 1 until ;",
      ": t11 2 0 DO 3 0 DO J I + . LOOP LOOP BEGIN BEGIN 1 UNTIL 1 UNTIL ;"),
     ("t12", ": t12 if begin dup while 1- dup 3 = if drop exit then repeat else 0 then >r r> ;",
      ": t12 IF BEGIN DUP WHILE 1- DUP 3 = IF DROP EXIT THEN REPEAT ELSE 0 THEN >R R> ;")],
]


class SeeSession(Session):
    """SEE of some words in RAM and of the same words in flash; then, in a
    second run, the text of SEE typed in again under new names and the two
    compiled forms compared."""

    def __init__(self, build, g, nostall=False):
        Session.__init__(self, build, "see%d" % (g + 1), nostall)
        self.group = SEE_GROUPS[g]
        self.text = {}
        s = self
        s.t("fast")
        s.t(SEE_SQ + " save", "ok", extra=60)
        for name, src, want in self.group:
            s.t(src)
        for where in ("RAM", "flash", "flash after a power cycle"):
            for name, src, want in self.group:
                s.page()
                s.t("see " + name, None, extra=12 * len(want.split()),
                    check=self.seen(where, name, want))
            if where == "RAM":
                s.t("save", "ok", extra=4 * sum(len(src) for _, src, _ in self.group))
            elif where == "flash":
                s.reset()
                s.t("fast")

    def seen(self, where, name, want):
        def fn(v, rows):
            got = see_text(rows)
            self.text[(where, name)] = got
            if got != want:
                return "SEE of %s in %s prints %r, expected %r" % (name, where, got, want)
            if where != "RAM" and got != self.text.get(("RAM", name)):
                return "SEE of %s prints another text from %s than from RAM" % (name, where)
        return fn

    def run(self, extra_args=()):
        Session.run(self, extra_args)
        names = [name for name, _, _ in self.group]
        if any(("RAM", n) not in self.text for n in names):
            self.failures.append("no text of SEE to type in again")
            return self
        b = Session(self.b, self.name + "-retype", self.nostall)
        b.t("fast")
        b.t(SEE_SQ + " save", "ok", extra=60)
        for name, src, want in self.group:
            b.t(src)
        for name in names:                                  # SEE's text, under a new name
            text = self.text[("RAM", name)].replace(": %s " % name, ": %sx " % name, 1)
            lines = see_lines(text)
            for line in lines:                              # (no "ok" inside a definition)
                b.t(line, "ok" if line is lines[-1] else "")
        b.look("retyped: " + " ".join(names), self.same(names))
        b.run()
        self.failures += ["(typed in again) " + f for f in b.failures]
        self.now += b.now
        self.checks = self.checks + b.checks
        return self

    def same(self, names):
        def fn(v, rows):
            d = RamDict(self.b, v)
            for n in names:
                if n not in d.words or n + "x" not in d.words:
                    return "%s or %sx is not in the RAM dictionary" % (n, n)
                a, c = d.body(n), d.body(n + "x")
                if a != c:
                    k = next((i for i in range(min(len(a), len(c))) if a[i] != c[i]), min(len(a), len(c)))
                    return ("%s typed in again from SEE's text compiles differently: item %d is %r, "
                            "was %r (%d and %d items)" % (n, k, c[k:k + 1], a[k:k + 1], len(c), len(a)))
                if len(a) < 4:
                    return "%s: the test found no body" % n
        return fn


def sc_see_misc(b):
    """SEE of data words, constants and kernel words; a word that a newer
    one hides; a listing longer than the screen."""
    s = Session(b, "see-misc")
    s.t("fast")
    s.t(SEE_SQ + " : t7 $fc02 $8123fc02 -1022 100000 0 ;")
    s.t("42 constant c1 variable v1 create a1 12 allot variable v2")
    s.t("7 v1 ! 5 a1 ! 9 v2 ! see c1", "42 CONSTANT c1 ok")
    s.t("see v1 see a1", "VARIABLE v1 \\ 7 CREATE a1 12 ALLOT \\ 5 ok")
    s.t("see v2 save see a1", "VARIABLE v2 \\ 9 CREATE a1 12 ALLOT \\ 5 ok", extra=250)
    s.t("create a1x 12 allot", "ok", check=lambda v, rows: None             # as SEE prints it
        if v["DP"] == v["FDP"] + 12 else "CREATE a1x 12 ALLOT: DP")
    s.t("42 CONSTANT c1x", "ok", check=lambda v, rows: None
        if RamDict(b, v).body("c1x") == [0x9282, ("word", 42), ("word", 0)] else "42 CONSTANT c1x")
    s.page()
    s.t("hex see t7 decimal", ": t7 FC02 8123FC02 FFFFFC02 186A0 0 ; ok", extra=100)
    s.t("see nosuch", "nosuch?")
    # words of the kernel are not listed
    s.t("1 2 see dup see here see then . .", "kernel kernel kernel 2 1 ok")
    # a word that a newer one hides is shown by its address; ICREATE and
    # MARKER words
    s.page()
    s.t(": cube dup sq * ; 5 constant sq see cube", "reDef sq : cube DUP &$%X * ; ok" % (b.ftop + 16),
        extra=60, shown=": cube dup sq * ; 5 constant sq see cube")
    s.t("empty marker m1 icreate tb 1 , see m1 see tb", "MARKER m1 ICREATE tb 1 H, 0 H, ok", extra=60)
    s.t("empty depth .", "0 ok")
    # a definition longer than the screen: SEE waits, a key goes on, Esc ends
    s.page()
    long = "abcdefghijklmnopqrst"
    s.t(": %s ;" % long)
    s.t(": big", "")
    for i in range(7):
        s.t(" ".join([long] * 3), "")
    s.t(";")
    s.page()

    def stopped(v, rows):
        if v["row"] != b.rows - 1 or rows[b.rows - 1].rstrip() != MORE or rows[b.rows - 2].strip() != long:
            return "SEE did not stop when the screen was full, with an arrow in the bottom row"
    s.keys("see big\\r")
    s.look("SEE, screen full", stopped, wait=250)
    s.keys("x")
    s.look("SEE, the rest", lambda v, rows: None
           if squeeze("".join(rows)).endswith(long + ";ok") and MORE not in "".join(rows)
           else "SEE did not go on after a key, or left its arrow", wait=150)
    s.page()
    s.keys("see big\\r")
    s.now += 250
    s.keys("\\e")
    s.t("depth .", "0 ok")
    return s


def sc_see(b, nostall=False):
    return [SeeSession(b, g, nostall) for g in range(len(SEE_GROUPS))] + [sc_see_misc(b)]


def sc_bench(b, nostall=False):
    """Speed: an empty loop and a loop of 8 primitives, 100000 times each,
    timed by the Forth itself with SysTick (6000 ticks per ms)."""
    out = {}

    def grab(key):
        def fn(v, rows):
            m = re.search(r"(\d+) +(\d+) +ok *$", "".join(rows).rstrip())
            if not m:
                return "no benchmark figures"
            out[key] = (int(m.group(1)), int(m.group(2)))
        return fn

    s = Session(b, "bench")
    s.out = out
    s.t("fast : ticks $e000f008 @ ; : ms. ticks swap - 6000 / . ;")
    s.t(": b0 ticks 100000 for next ms. ;")
    s.t(": b8 ticks 100000 for dup drop dup drop dup drop dup drop next ms. ;")
    s.t("b0 b8", None, extra=600, check=grab("ram-fast"))
    s.t("slow b0 b8", None, extra=6000, check=grab("ram-slow"))
    s.t("fast save b0 b8", None, extra=1000, check=grab("flash-fast"))
    s.t("slow b0 b8", None, extra=6000, check=grab("flash-slow"))
    return s


def bench_stock(b):
    """The same two loops on the unchanged RV003eForth (USART console)."""
    if not b.stock or not os.path.exists(b.stock):
        return None
    cmd = [b.emu, b.stock, "--ms", "7000",
           "--uart-in", ": ticks $e000f008 @ ; : ms. ticks swap - 6000 u/mod swap drop . ;\\r",
           "--uart-in", ": b0 ticks 100000 for next ms. ;\\r",
           "--uart-in", ": b8 ticks 100000 for dup drop dup drop dup drop dup drop next ms. ;\\r",
           "--uart-in", "b0 b8\\r"]
    p = subprocess.run(cmd, capture_output=True)
    with open(os.path.join(b.out, "bench-stock.log"), "w") as f:
        f.write(" ".join(cmd) + "\n" + p.stdout.decode("latin-1") + p.stderr.decode("latin-1"))
    m = re.search(r"b0 b8 +(\d+) +(\d+) +ok", p.stdout.decode("latin-1"))
    return (int(m.group(1)), int(m.group(2))) if m else None



# ------------------------------------------------- names, words by address
# The words of the kernel that have a name.  ANS: those whose name is in
# ANS Forth (X3.215-1994: CORE and its extension, DOUBLE, FACILITY,
# PROGRAMMING-TOOLS, STRING); they all keep their names.
ANS_NAMES = """
 ! # #> #S #TIB ' ( * + +! +LOOP , - . ." .( .R .S / /MOD 0< 1+ 1- 2* 2/ 2DROP 2DUP : ; < <# = > >IN
 >R ? ?DO ?DUP @ ABORT" ABS ACCEPT AGAIN ALIGNED ALLOT AND AT-XY BASE BEGIN BL C! C, C@ CELL+ CELLS
 CHAR CMOVE CODE COMPILE, CONSTANT COUNT CR CREATE D+ DECIMAL DEPTH DNEGATE DO DROP DUMP DUP ELSE
 EMIT EXECUTE EXIT FALSE FILL HERE HEX HOLD I IF J KEY LEAVE LITERAL LOOP LSHIFT MARKER MAX MIN MOD
 MS NEGATE OR OVER PAD PAGE PICK QUERY QUIT R> R@ RECURSE REPEAT ROT RSHIFT SEE SIGN SPACE SPACES
 SWAP THEN TIB TRUE TYPE U. U.R U< UM* UNLOOP UNTIL VARIABLE WHILE WORD WORDS XOR [ \\ ]
""".split()
OTHER_NAMES = """
 $" ?KEY AFT APP! ARSHIFT BEEP BIC BINARY BIS BIT C,FLUSH C,INIT C@SIGNED COLD CP CURSOR DP EMPTY
 END-CODE ENDIF FACTORY-RESET FAST FOR GLYPH! GLYPH@ H! H, H@ H@SIGNED HI I! ICREATE IERASE LIST
 NEXT NOT RESET
 RND
 SAVE SCR SLOW TITLE U/MOD eForth
""".split()
# The names that this version took away (build/manual/removed-names.txt).
REMOVED_NAMES = ["@EXECUTE", "HALIGNED", "'BOOT", "DIGIT", "EXTRACT", "DIGIT?", "NUMBER?", "TOKEN",
                 "NAME>"]


def kernel_names(b):
    """The names in the kernel's dictionary, newest first, out of the image."""
    img = open(os.path.join(b.dir, "forth.bin"), "rb").read()
    na, out = b.syms["KLAST"], []
    while na:
        n = img[na] & 0x1F
        out.append(img[na + 1:na + 1 + n].decode("latin-1"))
        na = img[na - 2] | img[na - 1] << 8
    return out


def helper_list(b):
    """BUILD_DIR/helpers.txt: {name: address text}."""
    out = {}
    with open(os.path.join(b.dir, "helpers.txt")) as f:
        for line in f:
            a, name = line.split()
            out[name] = a
    return out


def sc_names(b, nostall=False):
    """Which words have a name: the lists above against the kernel's
    dictionary; every name is found, and SEE prints its one line for each;
    the names taken away are unknown, and are in helpers.txt."""
    names = kernel_names(b)
    first = Session(b, "names1")
    if sorted(names) != sorted(ANS_NAMES + OTHER_NAMES) or len(set(names)) != len(names):
        a, c = set(names), set(ANS_NAMES + OTHER_NAMES)
        first.failures.append("the kernel's names are not those of the test's lists: only in the kernel "
                              "%s, only in the lists %s" % (sorted(a - c), sorted(c - a)))
    try:
        helpers = helper_list(b)
    except (OSError, ValueError) as e:
        helpers = {}
        first.failures.append("helpers.txt: %s" % e)
    for n, label in zip(REMOVED_NAMES, "ATEXE HALIGNED TBOOT DIGIT EXTRC DIGTQ NUMBQ TOKEN NAMET".split()):
        if helpers.get(n) != "&$%04X" % b.syms[label]:
            first.failures.append("helpers.txt has %s for %s, the build has it at $%04X"
                                  % (helpers.get(n), n, b.syms[label]))
    if any(n in helpers for n in names if n != 'ABORT"'):   # (its run time word has the same name)
        first.failures.append("helpers.txt lists a word that has a name")
    first.info.append("%d words with a name, %d of them ANS Forth names; %d inner words in helpers.txt"
                      % (len(names), len(ANS_NAMES), len(helpers)))
    # SEE of every name, as many to a line as fit (an unknown name would
    # end the line with an error)
    lines, line = [], ""
    for n in names:
        if len(line) + 5 + len(n) > LINE_MAX - 2 or line.count("see") == 8:
            lines.append(line)
            line = ""
        line += " see " + n
    lines.append(line)
    out, s = [first], first
    s.t("fast")
    for k, line in enumerate(lines):
        if len(s.checks) >= 14:
            s = Session(b, "names%d" % (len(out) + 1))
            out.append(s)
            s.t("fast")
        s.page()
        s.t(line.strip().lower(), "kernel" * line.count("see") + "ok", extra=8 * line.count("see"))
    # the names that are gone
    s = Session(b, "names%d" % (len(out) + 1))
    out.append(s)
    for n in REMOVED_NAMES:
        s.t("1 " + n.lower() if n != "DIGIT" else "1 36 digit", (n.lower() + "?"))
        s.t("' " + n.lower(), (n.lower() + "?"))
        if len(s.checks) >= 28:
            s.page()
    s.t("1 2 + .", "3 ok")
    return out


def sc_byaddr(b, nostall=False):
    """Inner words by address: &$1234 typed and compiled, EXECUTE, H, and
    COMPILE, ; what SEE shows of it and that this can be typed in again.
    A second run calls a saved word by its address."""
    try:
        h = helper_list(b)
    except (OSError, ValueError) as e:
        s = Session(b, "byaddr")
        s.failures.append("helpers.txt: %s" % e)
        return s
    p2, m2 = h["2+"], h["2-"]
    t1 = ": t1 %s %s %s ;" % (p2, m2, p2)
    use = "5 t1 . 5 t2 . 5 t3 . ."
    out = "7 7 9 5 ok"

    class ByAddr(Session):
        def __init__(self):
            Session.__init__(self, b, "byaddr")
            self.addr = None
            self.second = None

        def run(self, extra_args=()):
            Session.run(self, extra_args)
            if self.failures or self.addr is None:
                return self
            # the same again as far as the SAVE, so T1 has the same address
            # in flash; then a word that calls it by that address
            x = Session(b, "byaddr-saved")
            for line in common:
                x.t(line)
            x.t("save", "ok", extra=600)
            x.t(": t4 5 &%d ; t4 ." % self.addr, "7 ok")
            x.t("5 &$%X . see t4" % self.addr, "7 : t4 5 t1 ; ok", extra=200)
            x.t("save", "ok", extra=600)
            x.reset()
            x.t("t4 .", "7 ok")
            x.final.append(flash_clean)
            x.run()
            self.failures += ["(a saved word by address) " + f for f in x.failures]
            self.checks += x.checks
            self.now += x.now
            return self

    s = ByAddr()
    common = [t1,
              ": t2 [ %s h, ] ;" % p2[1:],
              ": t3 [ ' dup compile, %s compile, ' t1 compile, ] ;" % p2[1:]]

    def seen(want):
        # (helpers.txt has four digits, SEE prints an address below
        # $1000 with three: both forms can be typed)
        want = re.sub(r"&\$0+(?=[0-9A-F])", "&$", want)

        def fn(v, rows):
            got = see_text(rows)
            if got != want:
                return "SEE prints %r, expected %r" % (got, want)
        return fn

    def same(v, rows):
        d = RamDict(b, v)
        if d.body("t1") != d.body("t1x") or len(d.body("t1")) != 5:
            return "T1 typed in again from SEE's text compiles differently"

    def addr(v, rows):
        m = re.search(r"' t1 \. (\d+) +ok", "".join(rows))
        if not m or not b.syms["CTOP"] < int(m.group(1)) < 0x4000:
            return "no flash address for T1"
        s.addr = int(m.group(1))

    s.t("5 %s . 5 %s execute . 5 &%d ." % (p2, p2[1:], int(p2[2:], 16)), "7 7 7 ok")
    for line in common:
        s.t(line)
    s.t(use, out)
    s.page()
    s.t("see t1", None, check=seen(t1), extra=200)
    s.t(t1.replace("t1", "t1x"), "ok", check=same)          # SEE's text, typed in again
    s.t("5 t1x .", "7 ok")
    s.page()
    s.t("see t3", None, check=seen(": t3 DUP %s t1 ;" % p2), extra=200)
    # other prefixes go on working; forms that are no number; a name wins
    s.t("%1010 . $1F . #12 .", "10 31 12 ok")
    s.t("&", "&?")
    s.t("&xyz", "&xyz?")
    s.t(": bad &xyz", "&xyz?")
    s.t(": &7 99 ; &7 . : t5 &7 ; t5 .", "99 99 ok")
    s.page()
    s.t("empty")
    for line in common:
        s.t(line)
    s.t("save", "ok", extra=600)
    s.t(use, out)
    s.t("see t1", None, check=seen(t1), extra=200)
    s.t("' t1 .", None, check=addr)
    s.reset()
    s.t(use, out)
    s.t("see t1", None, check=seen(t1), extra=200)
    s.page()
    s.t("see t3", None, check=seen(": t3 DUP %s t1 ;" % p2), extra=200)
    s.final.append(expect_words(["t3", "t2", "t1"]))
    s.final.append(flash_clean)
    return s


# ------------------------------------------------------ graphics and buzzer
def sc_gfx(b, nostall=False):
    """The graphics characters, 0x80 .. 0x9F: EMIT, the picture, the
    cursor, scrolling.  EMIT shows nothing for the codes above them.  The
    quarter blocks in the image are those of the generator
    (../term/tools/mkgfx.py); the 16 characters behind them are the
    user's, erased flash in the image as built, so each shows as a full
    block here.  Character 127 is the arrow of the listings: EMIT shows
    it, and it does not get in the way of typing and Backspace."""
    s = Session(b, "gfx")
    count = b.syms["TERM_GFX_N"] + b.syms["TERM_USR_N"]
    n = 2 if b.cols >= 27 else 1                    # blanks between the glyphs of the chart
    head = " " * (3 + n) + (" " * n).join("01234567")
    # the chart word emits 8 codes in each of 6 rows, 128..175: the last
    # row ends after the last character that there is
    want = [(" %X" % (128 + 8 * k) + "".join(" " * n + (chr(128 + 8 * k + i) if 8 * k + i < count else "")
                                             for i in range(8))).rstrip() for k in range(6)]
    shapes = mkgfx.glyphs()
    if (count != len(shapes) + USER_N or b.last_glyph != 127 + count or USER_FIRST != 128 + len(shapes)
            or b.uglyph & 63 or b.font & 63):
        s.failures.append("test: %d graphics characters in the build, of them %d in mkgfx.py and %d the "
                          "user's, which should be two flash pages at 0x%04x"
                          % (count, len(shapes), USER_N, b.uglyph))
    if b.sim.font[768:] != b"".join(mkgfx.font_bytes(rows) for _, rows in shapes) + b"\xff" * 8 * USER_N:
        s.failures.append("behind the ASCII font the image should have the quarter blocks of mkgfx.py "
                          "and 128 bytes of erased flash")
    if b.sim.font[8 * (ord(MORE) - 32):768] != mkgfx.font_bytes(mkgfx.ARROW_DOWN):
        s.failures.append("the glyph of character %d is not the arrow down of mkgfx.py" % ord(MORE))

    def chart(v, rows):
        text = [r.rstrip() for r in rows]
        for k in range(16):
            w = head if k == 0 else want[k // 2 - 1] if k % 2 == 0 and k <= 12 else ""
            if text[k] != w:
                return "row %d is %r, expected %r" % (k, text[k], w)
        if (v["row"], v["col"]) != (4, 3 + n):
            return "cursor at row %d, column %d, expected on the first glyph of row 4" % (v["row"], v["col"])

    def scrolled(v, rows):
        text = [r.rstrip() for r in rows]
        if want[4] not in text:
            return "the chart row of 0xA0 is not on the screen any more"
        k = text.index(want[4])
        if k >= 9 or any(text[k - 2 * (4 - j)] != want[j] for j in range(6) if k - 2 * (4 - j) >= 0):
            return "the chart did not scroll in one piece (row of 0xA0 now in row %d)" % k

    s.t(': chart page ." %s"' % head, "")
    s.t("6 0 do cr cr i 8 * 128 + dup hex .", "")
    s.t("decimal 8 0 do %sdup i + emit loop" % ("space " * n), "")
    s.t("drop loop ;")
    # the chart, then the cursor parked on a glyph until a key comes
    s.keys("chart %d 4 at-xy key drop 0 17 at-xy\\r" % (3 + n))
    s.now += 900
    s.look("chart", chart)
    pic = s.picture("chart of the %d graphics characters" % count)
    s.keys(" ")
    s.now += 60
    # the first code without a glyph, the cursor keys' codes and 0xFF are
    # ignored; 0x141 is A
    s.t("%d emit 192 emit 201 emit 255 emit 321 emit" % (128 + count), "A ok")
    s.t("cr cr cr")
    s.look("three more lines", scrolled)
    s.picture("chart, scrolled")
    # the arrow: EMIT shows it (the picture is held against the font),
    # Backspace goes over it like over any character, and a line typed
    # after it is taken as ever
    s.page()
    s.t("127 emit 126 emit 127 emit", MORE + "~" + MORE + " ok")
    s.picture("the arrow, character 127")
    s.edit("127 emit 8 emit 66 emix\\bt 1 2x\\b3 + .", "127 emit 8 emit 66 emit 1 23 + .", "B24 ok")

    def keep(res):
        if b.default and os.path.exists(pic) and not s.failures:
            os.makedirs(b.manual, exist_ok=True)
            shutil.copyfile(pic, os.path.join(b.manual, "gfx-chart.png"))
    s.final.append(keep)
    return s


def glyph_store(ug, c, rows):
    """What GLYPH! does to the 128 bytes ug of the user's characters:
    returns (cells programmed, pages erased).  The same shape again:
    nothing.  A place that is blank is programmed as it is.  Else the
    page is erased and written again; cells that stay 0xFFFF are never
    programmed."""
    new, o = glyph_bytes(rows), 8 * (c - USER_FIRST)
    old = bytes(ug[o:o + 8])
    if old == new:
        return 0, 0
    page = o & ~63
    want = bytearray(ug[page:page + 64])
    want[o - page:o - page + 8] = new
    erase = old != b"\xff" * 8
    have = bytearray(b"\xff" * 64) if erase else bytearray(ug[page:page + 64])
    cells = sum(1 for h in range(0, 64, 2) if have[h:h + 2] == b"\xff\xff" and want[h:h + 2] != b"\xff\xff")
    ug[page:page + 64] = want
    return cells, int(erase)


def sc_glyph(b, nostall=False):
    """The user's characters, 144..159: GLYPH! writes a shape into the two
    flash pages that are theirs, GLYPH@ reads the shape of any character.
    Stage by stage, with a look at the flash and at the simulator's count
    of flash writes after each: a new shape, the same shape again (no
    write), another shape for a character that has one (the other seven
    of its page stay), both pages, wrong codes, rows of more than 8 bits,
    the picture, SAVE, a marker, EMPTY and a reset (the shapes stay),
    FACTORY-RESET (they go)."""
    c = Stages(b, "glyph", nostall)
    ug = bytearray(b"\xff" * 8 * USER_N)            # the user's characters, as they should be
    blank = b.kernel + b"\xff" * (b.syms["Flash_end"] - len(b.kernel))
    font, sy = b.sim.font, b.syms
    wide = 10 if b.cols >= 27 else 8                # an input line for the narrow screen too

    def define(s, code, rows, count, how=None, out="0 ok"):
        """Type rows and code GLYPH! (in decimal, or as how says), with
        DEPTH . behind it; adds what that should write to count."""
        w, e = glyph_store(ug, code, rows)
        count[0] += w
        count[1] += e
        nums = [how(r) for r in rows] if how else ["%d" % r for r in rows]
        s.t(" ".join(nums[:4]), "ok")
        s.t(" ".join(nums[4:]), "ok")
        s.t("decimal %d glyph! depth ." % code, out, extra=150)

    def flash_is(count, what):
        want = bytes(ug)

        def fn(res):
            got = user_glyphs(res.flash, b)
            bad = [USER_FIRST + k for k in range(USER_N) if got[8 * k:8 * k + 8] != want[8 * k:8 * k + 8]]
            if bad:
                return "%s: the characters %s are not as they should be in flash (%d is %s, expected %s)" % (
                    what, bad, bad[0], got[8 * (bad[0] - USER_FIRST):][:8].hex(),
                    want[8 * (bad[0] - USER_FIRST):][:8].hex())
            if count is not None and (res.prog16, res.erases) != tuple(count):
                return "%s: %d flash writes and %d page erases, expected %d and %d" % (
                    what, res.prog16, res.erases, count[0], count[1])
        return fn

    def rows_of(code):
        """What GLYPH@ should give for a character."""
        if code >= USER_FIRST:
            return glyph_rows(ug[8 * (code - USER_FIRST):8 * (code - USER_FIRST) + 8])
        return glyph_rows(font[8 * (code - 32):8 * (code - 32) + 8])

    def fetch(s, code):
        s.t("%d glyph@ .s" % code, " ".join("%d" % r for r in rows_of(code)) + " <sp ok")
        s.t("2drop 2drop 2drop 2drop depth .", "0 ok")

    ball = [0x3C, 0x7E, 0xFF, 0xFF, 0xFF, 0xFF, 0x7E, 0x3C]
    arrow = [0x08, 0x0C, 0xFE, 0xFF, 0xFE, 0x0C, 0x08, 0x00]       # not the same from left and right
    step = [0x80, 0xC0, 0xE0, 0xF0, 0xF8, 0xFC, 0xFE, 0x01]

    # 0: a fresh chip.  Two new shapes, one typed in binary; rows of more
    # than 8 bits; wrong codes.  The picture shows them, and a full block
    # for a character that has no shape yet.
    s = c.stage()
    n0 = [0, 0]
    s.t("binary", "ok")
    define(s, 150, arrow, n0, how=lambda r: "{:08b}".format(r), out="0 ok")
    s.t("decimal", "ok")
    define(s, 146, ball, n0)
    wide_rows = [0x181, -1, 0x1FF, 0, 256, 0xF0F, 0x3C + 0x10000, 1]
    define(s, 159, wide_rows, n0)
    for bad in (143, 160, 0, -1, 127):
        s.t("1 2 3 4 5 6 7 8 %d glyph!" % bad, "glyph?", extra=60)
        s.t("depth .", "0 ok")                      # the stack is cleared, as after any error
    s.page()
    s.t("150 emit 146 emit 159 emit 144 emit 143 emit 65 emit", "".join(map(chr, (150, 146, 159, 144, 143))) + "A ok")
    s.picture("two shapes, rows cut to 8 bits, a character without a shape")
    if glyph_bytes(arrow) != bytes([0x10, 0x30, 0x7F, 0xFF, 0x7F, 0x30, 0x10, 0x00]):
        s.failures.append("test: the table should hold a row with its bits in reverse order")
    s.final += [flash_is(n0, "new shapes"), flash_clean]

    # 1: the same shapes again write nothing; GLYPH@ gives back what
    # GLYPH! took (8 bits of a row), reads letters, the arrow and the
    # quarter blocks, and refuses codes that have no shape.  The shapes
    # are still there after the power was off.
    s = c.stage()
    n1 = [0, 0]
    define(s, 150, arrow, n1)
    define(s, 146, ball, n1)
    s.page()
    for code in (150, 159, 65, 127, 140, 137, 32, 145):
        fetch(s, code)
        s.page()
    if rows_of(140) != mkgfx.forth_rows(mkgfx.quadrant(12)) or rows_of(127) != mkgfx.forth_rows(mkgfx.ARROW_DOWN) \
            or rows_of(65)[0] != 0x7C:
        s.failures.append("test: the font of the image is not what the test takes it for")
    for bad in (31, 160, -1, 255):
        s.t("%d glyph@" % bad, "glyph?", extra=60)
        s.t("depth .", "0 ok")
    s.t("150 emit 146 emit", chr(150) + chr(146) + " ok")
    s.picture("the shapes after a power cycle")
    s.final += [flash_is(n1, "the same shapes again"),
                lambda res: None if res.flash == c.stages[0].result.flash else "the flash has changed"]

    # 2: both pages; another shape for a character that has one, in each
    # page: the page is erased once and the other characters of it stay.
    # A copy (GLYPH@ GLYPH!).  GLYPH! needs no room in the RAM dictionary
    # (it borrows the line buffers while the screen is off): words in RAM
    # are not touched, they run and are saved as ever.
    s = c.stage()
    n2 = [0, 0]
    s.t(": w1 150 emit 146 emit ;")
    body = "1 drop " * wide
    for k in range(6):
        s.t(": f%d %s;" % (k, body))
    s.look("the RAM dictionary", lambda v, rows: None if v["CP"] - sy["RDICT"] > sy["RDICT_SIZE"] // 3
           else "test: a third of the RAM dictionary should be in use here")
    define(s, 144, step, n2)
    define(s, 151, ball, n2)
    define(s, 152, step, n2)
    define(s, 158, arrow, n2)
    s.page()
    define(s, 150, step, n2)                        # page 0: one erase, 144 146 150 151 written
    define(s, 159, ball, n2)                        # page 1: one erase, 152 158 159 written
    w, e = glyph_store(ug, 153, rows_of(140))
    n2[0] += w
    s.t("140 glyph@ 153 glyph! depth .", "0 ok", extra=150)
    s.t("150 glyph@ 150 glyph! depth .", "0 ok", extra=150)   # a copy onto itself: nothing
    s.page()
    s.t("w1 f0 f5 depth .", chr(150) + chr(146) + "0 ok")
    s.t("save", "ok", extra=1.6 * b.syms["RDICT_SIZE"])
    s.t("w1 f0 f5 depth .", chr(150) + chr(146) + "0 ok")
    s.final += [flash_is(None, "both pages, new shapes for old"), flash_clean,
                lambda res: None if res.erases == n2[1] == 2 else "%d page erases, expected 2" % res.erases]

    # 3: a marker and EMPTY leave the shapes alone, FACTORY-RESET does
    # not: it erases the two pages with the saved words.
    s = c.stage()
    s.t("marker m1 : w2 153 emit ; save", "ok", extra=200)
    s.t("w1 w2", chr(150) + chr(146) + chr(153) + " ok")
    s.picture("shapes of both pages, after SAVE and a power cycle")
    s.t("m1", "ok", extra=250)
    s.t(": w3 ; empty w1", chr(150) + chr(146) + " ok")
    fetch(s, 150)
    fetch(s, 153)
    s.final += [flash_is(None, "marker and EMPTY"), flash_clean]
    s = c.stage()
    s.t("factory-reset", None, extra=600)
    s.look("after FACTORY-RESET", lambda v, rows: None if "eForth" in rows[1] else "no banner")
    for k in range(len(ug)):
        ug[k] = 0xFF
    fetch(s, 150)
    s.t("150 emit", chr(150) + " ok")
    s.picture("after FACTORY-RESET: a full block again")
    s.final += [lambda res: None if res.flash == blank else "FACTORY-RESET: the flash is not as built",
                lambda res: None if res.erases >= 3 else "FACTORY-RESET: %d page erases, expected the two "
                "pages of the user's characters and those of the saved words" % res.erases]

    # 5: too few rows on the stack: the error of any word that takes more
    # than there is.  The character has got a shape of what lies beyond
    # the stack by then, but nothing else is written; inside a word, and
    # with the screen off (FAST), GLYPH! works as at the prompt.
    s = c.stage()
    s.deep = True                                   # (it takes 5 cells from beyond the data stack and
    s.t("1 2 3 150 glyph!", "underflow", extra=150)  # leaves 2 there, in the far end of the return stack)
    s.t("1 2 + . depth .", "3 0 ok")
    s.t(": t 8 0 do i loop 151 glyph! ; fast t slow depth .", "0 ok", extra=200)
    s.t("151 emit", chr(151) + " ok")
    s.picture("a shape made by a word, with the screen off")

    def only(res):
        got = user_glyphs(res.flash, b)
        if got[8 * 7:8 * 8] != glyph_bytes(range(8)) or any(
                got[8 * k:8 * k + 8] != b"\xff" * 8 for k in range(USER_N) if k not in (6, 7)):
            return "after an underflow in 150 GLYPH! and a shape for 151: other characters changed, or 151 is wrong"
    s.final += [only, flash_clean, expect_erases(0)]
    return c


def sc_scratch(b, nostall=False):
    """The free part of the RAM dictionary, from CP @ up, as the scratch
    memory of a program (README): the kernel leaves it alone unless
    something is compiled."""
    s = Session(b, "scratch")
    s.t(": buf cp @ 64 + ;")
    s.t(": fl buf 100 165 fill ;")
    s.t(": ck 0 100 0 do buf i + c@ + loop . ;")
    s.t("save", "ok", extra=600)
    s.t("fl ck", "16500 ok")
    s.page()
    s.t("-123456789 . hex 7fffffff u. decimal 5 8 .r", "-123456789 7FFFFFFF 5 ok")
    s.t("char A . ' buf drop 1 2 3 .s 2drop drop", "65 1 2 3 <sp ok")
    s.t("nosuchword", "nosuchword?")
    s.t("see buf", None)
    s.t("words", None)
    s.keys("\\e")
    s.now += 60
    s.page()
    s.t("ck", "16500 ok")
    # words that are not saved yet: BUF moves up with CP, they are not hit
    s.t(": tw 2 * ;")
    s.t("fl 21 tw . ck", "42 16500 ok")
    s.t("save", "ok", extra=600)
    s.t("fl 21 tw . ck", "42 16500 ok")
    s.final.append(flash_clean)
    return s


def cursor_lit(b, png, dump):
    """(cursor cell inverted, cursor cell plain) in a picture: one scan
    line through the middle of the cursor's row."""
    w, h, px = simcheck.read_png(png)
    rows, crow, ccol = b.sim.screen_of(dump)
    row = px[b.sim.vtop + (crow * 8 + 3) * 4]
    return (row == b.sim.expected_line(rows[crow], 3, ccol, b.sim.x0, None),
            row == b.sim.expected_line(rows[crow], 3, None, b.sim.x0, None))


class Kit(Session):
    """The kernel's words for games: SCR, CURSOR, RND.  Two runs that
    differ by 3 ms in the moment one line is typed: RND must give other
    numbers then."""

    def __init__(self, build):
        Session.__init__(self, build, "kit")
        self.pair = [self.script("kit", 0), self.script("kit-later", 3)]

    def script(self, name, wait):
        b = self.b
        s = Session(b, name)
        sy = b.syms
        blink = sy["vid_blink"]
        s.letters = None

        def stored(v, rows):
            if rows[1][5] != "B" or rows[0].split() != ["66", "32", "ok"]:
                return "5 1 SCR C! did not put a B into column 5 of row 1, or C@ did not read it"

        def cur(want):
            return lambda v, rows: None if v["mem"][1][blink - v["mem"][0]] == want else \
                "the blink mask is %d, expected %d" % (v["mem"][1][blink - v["mem"][0]], want)

        def letters(v, rows):
            t = squeeze("".join(rows))
            if len(t) != 62 or t[60:] != "ok" or not all("A" <= c <= "Z" for c in t[:60]):
                return "expected 60 letters A..Z"
            if len(set(t[:60])) < 12:
                return "only %d different letters among 60" % len(set(t[:60]))
            s.letters = t[:60]

        def spread(v, rows):
            n = [int(x) for x in re.findall(r"\d+", "".join(rows).rsplit("; r3", 1)[-1])]
            if len(n) != 7 or sum(n) != 2100 or min(n) < 200 or max(n) > 400:
                return "2100 x 7 RND: the seven numbers came %s times, expected about 300 each" % n

        # RND first: nothing has used the SysTick counter yet (no MS, no BEEP)
        s.t(": rl 60 0 do 26 rnd 65 + emit loop ;")
        s.now += wait
        s.t("page rl", None, check=letters, extra=200)
        s.page()
        s.t("1 rnd . 0 rnd 0 rnd = . 1000000 rnd 1000000 u< .", "0 0 -1 ok")
        s.t(": r2 -1 2000 0 do 7 rnd 7 u< and loop . ; r2", "-1 ok", extra=2500)
        s.t("create h 28 allot")
        s.t(": r3 h 28 0 fill 2100 0 do 1 7 rnd cells h + +! loop", "", blind=True)
        s.t("7 0 do i cells h + @ . loop ; r3", None, check=spread, extra=3000)
        s.page()
        # SCR
        s.t("0 0 scr . 3 2 scr 0 0 scr - .", "%d %d ok" % (sy["vid_screen"], 2 * b.cols + 3))
        s.t("%d %d scr 0 0 scr - ." % (b.cols - 1, b.rows - 1), "%d ok" % (b.cols * b.rows - 1))
        s.t("page 66 5 1 scr c! 5 1 scr c@ . 0 0 scr c@ .", None, check=stored)
        # CURSOR
        shots = []
        for f, want in (("0", 0), ("1", sy["VID_BLINK"]), ("0", 0), ("-5", sy["VID_BLINK"])):
            s.t(f + " cursor", check=cur(want))
            if f in "01":
                for k in range(5):                  # (the cursor is on for 16 frames, off for 16)
                    s.now += 110
                    shots.append((f, len(s.pics)))
                    s.picture("frame %d after %s CURSOR" % (k, f))

        def blinks(res):
            for f in "01":
                lit = [cursor_lit(b, s.pics[k][0], s.dumped[s.pics[k][1][0]]) for g, k in shots if g == f]
                inv, plain = sum(x for x, y in lit), sum(y for x, y in lit)
                if f == "0" and (inv or plain != len(lit)):
                    return "0 CURSOR: the cursor shows in %d of %d frames" % (inv, len(lit))
                if f == "1" and not (inv and plain and inv + plain == len(lit)):
                    return "1 CURSOR: the cursor shows in %d of %d frames, expected some" % (inv, len(lit))
        s.final.append(blinks)
        s.final.append(expect_erases(0))
        return s

    def run(self, extra_args=()):
        for x in self.pair:
            x.run()
            self.failures += ["(%s) %s" % (x.name, f) for f in x.failures]
            self.checks += x.checks
            self.now += x.now
            self.result = x.result
        a, c = self.pair
        if not self.failures and a.letters == c.letters:
            self.failures.append("RND gave the same 60 numbers when the line was typed 3 ms later")
        return self


def sc_kit(b, nostall=False):
    return Kit(b)


# Machine code for the tests of CODE (README, "Machine code"):
#   inc   addi x8,x8,1
#   bits  mv x11,x8 / li x8,0 / 1: beqz x11,2f / andi x12,x11,1 /
#         add x8,x8,x12 / srli x11,x11,1 / j 1b / 2:
#   rp@   addi x9,x9,-4 / sw x8,0(x9) / mv x8,x2
CODE_INC = "code inc $0405 h, end-code"
CODE_BITS = ["code bits $85a2 h, $4401 h, $c591 h, $0015f613 ,",
             "$9432 h, $8185 h, $bfdd h, end-code"]
BITS_BYTES = bytes.fromhex("a285 0144 91c5 13f61500 3294 8581 ddbf 8281")


def sc_code(b, nostall=False):
    """CODE and END-CODE: words in machine code, typed in as opcodes."""
    s = Session(b, "code")
    use = "41 inc . 255 bits . $80000001 bits . 0 bits . t ."
    out = "42 8 2 0 3 ok"

    def seen(name):
        def fn(v, rows):
            t = squeeze("".join(rows))
            k = t.rfind("see" + name)
            if not t[k + 3 + len(name):].startswith("CODE" + name) or not t.endswith("ok"):
                return "SEE %s does not show CODE %s" % (name, name)
        return fn

    def listed(v, rows):
        if not squeeze("".join(rows)).split("words", 1)[-1].startswith("tbitsinc"):
            return "WORDS does not begin with t bits inc"

    s.t(CODE_INC)
    for line in CODE_BITS:
        s.t(line)
    s.t(": t 5 inc inc bits ;")
    s.t(use, out)
    s.page()
    s.t("see inc", None, check=seen("inc"), extra=300)
    s.t("see bits", None, check=seen("bits"), extra=300)
    s.t("words", None, check=listed, extra=600)
    s.keys("\\e")
    s.now += 60
    s.page()
    s.t("save", "ok", extra=600)
    s.t(use, out)
    # EMPTY takes an unsaved code word away, a MARKER word a saved one
    s.t("code tmp $0409 h, end-code 1 tmp .", "3 ok")
    s.t("empty")
    s.t("tmp", "tmp?")
    s.page()
    s.t("marker mm")
    s.t("code tmp $0409 h, end-code save", "ok", extra=600)
    s.t("5 tmp .", "7 ok")
    s.t("mm", "ok", extra=600)
    s.t("tmp", "tmp?")
    s.t(use, out)
    s.page()
    # a code word that was begun and not ended goes with the next error
    s.t("code half $0405 h,")
    s.t("nosuchword", "nosuchword?")
    s.t("half", "half?")
    s.reset()
    s.t(use, out)
    s.t("see bits", None, check=seen("bits"), extra=300)
    s.t("words", None, check=listed, extra=600)
    s.keys("\\e")
    s.now += 60

    def opcodes(res):
        if BITS_BYTES not in res.flash[b.syms["CTOP"]:]:
            return "the opcodes of BITS are not in the flash as they were typed"
        if res.words() != ["t", "bits", "inc"]:
            return "saved words: %s" % res.words()
    s.final.append(opcodes)
    s.final.append(flash_clean)
    return s


def sc_recurse(b, nostall=False):
    """RECURSE, and how deep a word can call itself."""
    s = Session(b, "recurse")
    use = "5 fa . 10 fa . 20 su . g ."
    out = "120 3628800 210 2 ok"

    def seen(v, rows):
        t = squeeze("".join(rows))
        if not t.endswith(":faDUP1>IFDUP1-RECURSE*THEN;ok"):
            return "SEE fa does not show the definition, with RECURSE"

    s.t(": fa dup 1 > if dup 1- recurse * then ;")
    s.t(": su dup if dup 1- recurse + then ;")
    s.t(": g 1 ;")
    s.t(": g g 1+ ;", None)                         # (calls the G before; "reDef g")
    s.t(use, out)
    s.t("see fa", None, check=seen, extra=600)
    s.t(": fax DUP 1 > IF DUP 1- RECURSE * THEN ; 5 fax .", "120 ok")   # SEE's text again
    s.page()
    s.t("save", "ok", extra=600)
    s.t(use, out)
    s.t("see fa", None, check=seen, extra=600)
    s.reset()
    s.t(use, out)
    s.t("see fa", None, check=seen, extra=600)
    s.page()
    # Depth.  Each level takes a cell of the return stack; an interrupt
    # puts its 48 bytes below that, two of them while a tone is on, and
    # what does not fit into the return stack lands on the oldest numbers
    # of the data stack.  DZ waits at the deepest level, for interrupts.
    s.deep = True
    s.t(": dz dup if 1- recurse else drop 3000 begin 1- dup", "", blind=True)
    s.t("0 = until drop then ;")
    s.page()
    s.t("11 22 33 33 dz . . .", "33 22 11 ok", extra=250)       # 34 levels
    s.t("11 22 33 3000 900 beep 21 dz . . .", "33 22 11 ok", extra=250)     # 22 levels, with a tone
    s.now += 900

    def deeper(v, rows):                            # 40 levels: the numbers are gone,
        t = squeeze("".join(rows))                  # and the Forth still answers
        if "332211" in t.rsplit("dz", 1)[-1] or not t.endswith("ok"):
            return "40 levels deep: expected damage to the data stack, and ok"
    s.t("11 22 33 39 dz . . .", None, check=deeper, extra=250)
    s.t("1 2 + .", "3 ok")
    s.final.append(flash_clean)
    return s


def tones(edges, gap_ms=30):
    """The buzzer's edges, split where it was quiet for gap_ms."""
    out = []
    for e in edges:
        if out and e[0] - out[-1][-1][0] < gap_ms * 48000:
            out[-1].append(e)
        else:
            out.append([e])
    return out


def beep_half(hz):
    """Half period of hz in CPU cycles, as BEEP rounds it."""
    return 32 * (750000 // hz)


def beep_edges(hz, ms):
    """Edges of hz ms BEEP: it ends with the first one that goes down at or
    after the time is over."""
    n = -(-ms * 48000 // beep_half(hz))
    return n + (n & 1)


def tone_fault(t, hz, ms, jitter=None, what="tone", lame=False):
    """None if the edges t are those of hz ms BEEP (starting high, ending
    low), else what is wrong.  jitter: the most an edge may be off its
    place, in cycles (edge to edge of the band).  lame: a build that
    cannot keep up with this pitch while the screen is on - edges may be
    left out, the length must still be right."""
    n, half = beep_edges(hz, ms), beep_half(hz)
    lv = [e[1] for e in t]
    if not lv or lv[0] != 1 or lv[-1] != 0 or any(a == c for a, c in zip(lv, lv[1:])):
        return "%s: the pin does not go high, low, ..., low" % what
    if lame:
        if len(t) > n or abs(t[-1][0] - t[0][0] - (n - 1) * half) > 2 * half + 24000:
            return "%s: %d edges in %.2f ms, expected %d or fewer in %.2f ms" % (
                what, len(t), (t[-1][0] - t[0][0]) / 48000.0, n, (n - 1) * half / 48000.0)
        return None
    if len(t) != n:
        return "%s: %d edges, expected %d" % (what, len(t), n)
    mean = (t[-1][0] - t[0][0]) / (len(t) - 1)
    if abs(mean - half) > max(half * 0.0005, 3000 / (len(t) - 1)):  # (an edge can be 2 scan lines late)
        return "%s: half period %.1f cycles, expected %d" % (what, mean, half)
    if jitter is not None and tone_jitter(t, hz) > jitter:
        return "%s: edges up to %d cycles off their places, expected %d at most" % (
            what, tone_jitter(t, hz), jitter)
    return None


def tone_jitter(t, hz):
    dev = [e[0] - t[0][0] - k * beep_half(hz) for k, e in enumerate(t)]
    return max(dev) - min(dev)


def sc_beep(b, nostall=False):
    """BEEP: pitch, length, silence, a tone cut off by the next; MS, the
    picture and the keyboard while a tone is on; FAST; SAVE."""
    s = Session(b, "beep")
    s.pins = True
    # an edge waits for the rest of a scan line: of the next one at 31
    # columns, of the one after it at 23, where the rests are shorter; and
    # the 23 column build with the looped pixel routine cannot keep up with
    # tones above 2 kHz while the screen is on (snd.S)
    late = b.sim.period * (1 if b.cols == 31 else 2) + 150
    lame = b.cols != 31 and not b.sim.unrolled
    slow = 3 if b.cols == 31 else 6                 # ms that a BEEP or two may take
    s.t("1000 200 beep")
    s.now += 230
    s.t(": m 2000 2 beep 250 ms 3000 2 beep ; m", extra=300)
    s.now += 60
    s.t(": r 500 1000 beep 300 ms 4000 50 beep ; r", extra=330)
    s.now += 110
    s.t(": q 800 2000 beep 100 ms 0 0 beep ; q", extra=130)
    s.now += 60
    s.t("0 100 beep 100 0 beep")
    s.now += 60
    s.t("440 2500 beep")
    t6 = s.now
    for k in range(3):
        s.picture("frame %d during a tone" % k)
        s.now += 9
    t0 = s.now
    s.keys("11111 22222 + .")                       # typed while the tone is on ...
    s.now = t0 + 15
    for k in range(3):
        s.picture("frame %d while keys come in during a tone" % k, moving=True)
        s.now += 5
    s.now = max(s.now, t0 + 150)
    s.keys("\\r")
    s.now += 150

    def typed(v, rows):
        if not squeeze("".join(rows)).endswith("11111 22222 + . 33333 ok".replace(" ", "")):
            return "the line typed during the tone did not come out right"
    s.look("11111 22222 + . (typed during a tone)", typed)
    s.now = max(s.now, t6 + 2600)
    s.t("fast 2000 100 beep 200 ms slow", extra=220)
    s.now += 60
    s.t(": z 1 ; 1000 400 beep save", extra=120)
    s.now += 450

    def judge(res):
        ts = tones(s.edges)
        if len(ts) != 8:
            return "%d tones on the buzzer pin, expected 8 (edges: %s)" % (len(ts), [len(t) for t in ts])
        t1, t2, t3, t4, t5, t6, t7, t8 = ts
        # 500 Hz for 300 ms, then cut off by a tone of 4000 Hz (if the pin
        # was high, BEEP itself took it low: one edge more)
        n4 = len(t4) if lame else beep_edges(4000, 50)
        if lame:
            n4 = len(t4) - next((k for k in range(len(t4) - 1) if t4[k + 1][0] - t4[k][0] < 40000), 0)
        split = len(t4) - n4
        d = (t3[0][0] - t2[0][0]) / 48000.0
        len8 = (t8[-1][0] - t8[0][0]) / 48000.0
        gap8 = max(c[0] - a[0] for a, c in zip(t8, t8[1:])) / 48000.0
        errs = [
            tone_fault(t1, 1000, 200, jitter=late, what="1000 200 BEEP"),
            tone_fault(t2, 2000, 2, what="2000 2 BEEP"),
            tone_fault(t3, 3000, 2, what="3000 2 BEEP", lame=lame),
            # (BEEP itself, a multiplication and a division, takes 1 to 5 ms with the screen on)
            None if 249.8 <= d <= slow + 250 else "250 MS, then BEEP, took %.2f ms" % d,
            None if 298 <= split <= 2 * slow + 300 else
            "500 Hz for 300 MS, then cut off: %d edges, expected 300 and a few" % split,
            tone_fault(t4[split:], 4000, 50, what="4000 50 BEEP after a tone", lame=lame),
            None if 158 <= len(t5) <= 3 * slow + 160 and t5[-1][1] == 0 else
            "800 Hz stopped by 0 0 BEEP after 100 MS: %d edges, last level %d" % (len(t5), t5[-1][1]),
            tone_fault(t6, 440, 2500, jitter=late, what="440 2500 BEEP"),
            tone_fault(t7, 2000, 100, jitter=200, what="2000 100 BEEP, screen off"),
            # the CPU stands still while SAVE writes: edges are left out, the length stays
            # (the first edge can be 3 ms late as well)
            None if 400 <= len(t8) <= 800 and t8[-1][1] == 0 and gap8 < 4.5 and 396 <= len8 <= 401.5 else
            "tone during SAVE: %d edges in %.2f ms, last level %d, longest pause %.2f ms" % (
                len(t8), len8, t8[-1][1], gap8),
        ]
        errs = [e for e in errs if e]
        if errs:
            return "; ".join(errs)
        m = re.search(r"over the run.*line period (\d+)\.\.(\d+) cycles", res.text)
        if not m or m.group(1) != m.group(2):
            return "the line period changed during the run"
        lat = re.search(r"irq 38 .*latency min/avg/max \d+/[\d.]+/(\d+)", res.text)
        s.info.append("BEEP, screen on: edges up to %.1f us late (a scan line is %.1f us); screen off: "
                      "%.1f us.  250 MS and the next BEEP took %.2f ms.  Line interrupt entered at most %s cycles after its "
                      "request; %d frames checked during tones, none with a late or dark scan line."
                      % (max(tone_jitter(t1, 1000), tone_jitter(t6, 440)) / 48.0, b.sim.period / 48.0,
                         tone_jitter(t7, 2000) / 48.0, d, lat.group(1) if lat else "?", len(s.picres)))
    s.final.append(judge)
    return s


# -------------------------------------------------------------------- games
# Words of the games' files that are there only to make the shapes: the
# file itself throws them away again (EMPTY), they are never saved.
THROWN = {"paddle.fth": ["HALF", "DOTS"], "cave.fth": ["LOWERED", "TAKE"]}


def glyph_ms(line):
    """Time for the flash writes of the GLYPH! in a typed line: up to a
    page erase and 32 cells each (DOTS of paddle.fth runs it 16 times)."""
    w = line.upper().split()
    return 110 * (w.count("GLYPH!") + 16 * w.count("DOTS"))


def fth_lines(name):
    """The lines of a source file in ../examples that a user types in: all
    but the empty ones and the comments."""
    path = os.path.join(HERE, "..", "examples", name)
    with open(path, encoding="ascii") as f:
        lines = [l.rstrip("\n") for l in f]
    long = [l for l in lines if len(l) > 80]
    return [l for l in lines if l.strip() and not l.startswith("\\")], long


class Typed(Session):
    """Types a source file as a user would, line by line through the PS/2
    keyboard.  Looks at the screen after every line that ends a definition
    (inside a colon definition the Forth prints no ok).  Notes how full
    the RAM dictionary is before each SAVE and what the SAVE added to the
    flash."""

    def __init__(self, build, name, source, load=None):
        Session.__init__(self, build, name, load=load)
        self.parts = []             # [RAM dictionary bytes, flash bytes] per SAVE
        self.data = None            # data space taken
        lines, long = fth_lines(source)
        if long:
            self.failures.append("%s has lines of more than 80 characters" % source)
        inside, made = False, None
        sy = build.syms

        def defined(name):
            """The newest word is name (an error in a colon definition
            ends with an ok too, after its ";")."""
            def fn(v, rows):
                a, d = v["mem"]
                na = v["LAST"] - a
                if na < 0 or d[na + 1:na + 1 + (d[na] & 0x1F)].decode("latin-1") != name:
                    return "the definition of %s failed" % name
            return fn

        for line in lines:
            w = line.split()
            made = None
            if w[0] == ":":
                inside, name = True, w[1]
            if inside and w[-1] == ";":
                inside, made = False, defined(name)
            if w == ["SAVE"]:
                part = [0, 0, 0]
                self.parts.append(part)

                def before(v, rows, part=part):
                    part[0] = v["CP"] - sy["RDICT"]
                    part[2] = v["FCP"]
                    if part[0] > sy["RDICT_SIZE"]:
                        return "RAM dictionary over full"

                def after(v, rows, part=part):
                    part[1] = v["FCP"] - part[2]
                    if v["CP"] != sy["RDICT"]:
                        return "the RAM dictionary is not empty after SAVE"
                    self.data = v["DP"]
                    self.result_fcp = v["FCP"]
                self.look("before SAVE", before)
                self.t(line, "ok", extra=1.6 * sy["RDICT_SIZE"], check=after)
            else:
                self.t(line, "" if inside else "ok", blind=inside,
                       extra=12 * len(w) + 2 * len(line) + (0 if inside else glyph_ms(line)), check=made)

    def summary(self, dp0):
        return "%s; in all %d bytes of flash, %d of data space" % (
            ", ".join("part %d: %d bytes of RAM dictionary (%d in flash)" % (k + 1, p[0], p[1])
                      for k, p in enumerate(self.parts)), sum(p[1] for p in self.parts), self.data - dp0)


class Game(Session):
    """A game from ../examples: one run types gamekit.fth in and saves it,
    the next one the game's source; a third starts from that flash and
    plays."""

    def __init__(self, build, name, source):
        Session.__init__(self, build, name)
        self.kit = Typed(build, name + "-kit", "gamekit.fth")
        self.typing = Typed(build, name + "-typed", source, load=os.path.join(build.out, name + "-kit.flash"))
        # the file gives the user's characters the shapes it draws with,
        # and only its saved words are left of it
        self.typing.final.append(expect_glyphs(source.split(".")[0]))
        self.typing.final.append(lambda res: None if not set(res.words()) & set(THROWN.get(source, []))
                                 else "a helper word of %s was saved" % source)
        self.typing.final.append(flash_clean)
        self.play = Session(build, name + "-play", load=os.path.join(build.out, name + "-typed.flash"),
                            to=build.syms["VTOP"])
        self.play.pins = True

    def run(self, extra_args=()):
        for x, what in ((self.kit, "typing gamekit.fth"), (self.typing, "typing"), (self.play, "playing")):
            x.run()
            self.failures += ["(%s) %s" % (what, f) for f in x.failures]
            self.checks += x.checks
            self.now += x.now
            self.result = x.result
            self.info += x.info
            if x.failures:
                break
        return self


def cells_with(rows, code):
    return [(x, y) for y, r in enumerate(rows) for x, ch in enumerate(r) if ord(ch) == code]


def paddle_vars(b, v):
    """The cells of the bat-and-ball game, read from a dump: G of
    gamekit.fth (for each player the top point row of that bat, the points
    it has still to go, the score) and T are the first of the data space,
    BX BY DX DY of paddle.fth come next."""
    a, d = v["mem"]
    o = b.syms["DPP"] - a
    n = [int.from_bytes(d[o + 4 * k:o + 4 * k + 4], "little", signed=True) for k in range(11)]
    return {"pos": n[0:2], "dir": n[2:4], "pts": n[4:6], "t": n[6],
            "bx": n[7], "by": n[8], "dx": n[9], "dy": n[10]}


# The bat-and-ball game draws with points, four to a character cell: the
# characters 128..143 are a cell's four quarters, 128 + 1 (upper left) + 2
# (upper right) + 4 (lower left) + 8 (lower right).  144..159 are the same
# with round dots for the quarters: the cell that the ball is in.
PADDLE_NET = set((30, y) for y in range(5, 34, 2))

# The graphics characters that each game shows (its sources say which):
# every code from 128 on that a test finds on a game's screen must be one
# of these, and inside the range that has glyphs (Session.codes).
# The shapes other than quarter blocks are user's characters, which each
# game defines with GLYPH! lines in its source: SHAPE has the codes of
# blocks.fth and trails.fth by name (from mkgfx.py, which prints those
# lines), paddle.fth makes the 16 round dots 144..159.
SHAPE = {}
for _game in sorted(mkgfx.GAME_GLYPHS):
    for _code, _key in mkgfx.GAME_GLYPHS[_game]:
        assert SHAPE.setdefault(_key, _code) == _code, "one shape, two codes: " + _key

# cave.fth draws its own: the bat with its wings up and with its wings
# down, 8 x 6 pixels, and the two ends of a column of rock, each two cells
# wide.  The file has the same pictures, the bat's as binary numbers.
CAVE_BAT = [mkgfx.pic("""
    #......#
    ##.##.##
    ########
    .######.
    ..####..
    ...##...
    ........
    ........"""), mkgfx.pic("""
    ..#..#..
    ..####..
    .######.
    ########
    ##.##.##
    #......#
    ........
    ........""")]
CAVE_ROCK = [mkgfx.pic("""
    ########
    ########
    .#######
    .#######
    ..####.#
    ...##...
    ...#....
    ........"""), mkgfx.pic("""
    ########
    ########
    #######.
    ######..
    #####...
    ####....
    .###....
    ..#....."""), mkgfx.pic("""
    .....#..
    ....###.
    ...#####
    ..######
    .#######
    .#######
    ########
    ########"""), mkgfx.pic("""
    ........
    ...#....
    ..###...
    ######..
    #######.
    ########
    ########
    ########""")]
CAVE_ROOF = (131, 135, 139, 143)                    # the upper half of a cell and quarters below it
CAVE_FLOOR = (140, 141, 142, 143)                   # the lower half and quarters above it
CAVE_HANG, CAVE_STAND = 156, 158                    # the ends of the rock: + 1 for the right half


def cave_shapes():
    """The 16 characters of cave.fth, 144 on.  For each picture of the bat
    six: the picture 0, 2, 4 and 6 pixel rows down, as far as it is in its
    own cell, then for 4 and 6 rows down the part in the cell below."""
    out = []
    for bat in CAVE_BAT:
        strips = [["." * 8] * k + bat + ["." * 8] * (8 - k) for k in (0, 2, 4, 6)]
        out += [st[:8] for st in strips] + [st[8:] for st in strips[2:]]
    return out + CAVE_ROCK


GAME_CODES = {
    "paddle": set(range(128, 160)),                 # quarter blocks, round dots
    "blocks": set(c for c, _ in mkgfx.GAME_GLYPHS["blocks"]),   # block, box, lines and corners of the frame
    "trails": {143} | set(c for c, _ in mkgfx.GAME_GLYPHS["trails"]),   # wall (a full block), trails, heads, cross
    "cave": set(CAVE_ROOF + CAVE_FLOOR) | set(range(144, 160)),         # roof, floor, rock; the bat, the rock's ends
}


def game_glyphs(*games):
    """The 128 bytes of the user's characters after the games' files were
    typed in, one after the other, into a fresh flash."""
    ug = bytearray(b"\xff" * 8 * USER_N)
    for g in games:
        if g == "paddle":
            for m in range(16):
                ug[8 * m:8 * m + 8] = mkgfx.font_bytes(mkgfx.dots(m))
        elif g == "cave":
            for m, rows in enumerate(cave_shapes()):
                ug[8 * m:8 * m + 8] = mkgfx.font_bytes(rows)
        else:
            for code, key in mkgfx.GAME_GLYPHS[g]:
                ug[8 * (code - USER_FIRST):8 * (code - USER_FIRST) + 8] = mkgfx.font_bytes(mkgfx.SHAPES[key][1])
    return bytes(ug)


def expect_glyphs(*games):
    """Final check: the user's characters are those of the games."""
    def fn(res):
        got, want = user_glyphs(res.flash, res.b), game_glyphs(*games)
        bad = [USER_FIRST + k for k in range(USER_N) if got[8 * k:8 * k + 8] != want[8 * k:8 * k + 8]]
        if bad:
            return "after %s the user's characters %s do not have the shapes that mkgfx.py draws " \
                   "(for cave.fth: CAVE_BAT and CAVE_ROCK)" % (
                " and ".join(g + ".fth" for g in games), bad)
    return fn


def codes_note(name, sessions):
    seen = sorted(set(c for s in sessions for c in s.codes_seen))
    return "  graphics characters on the screen: %s (allowed: %d of the 128..%d that have glyphs)" % (
        " ".join("%d" % c for c in seen), len(GAME_CODES[name]), sessions[0].b.last_glyph)


def paddle_points(rows):
    """The lit points (x 0..61, y 4..33) of the text rows 2..16."""
    out = set()
    for y in range(2, 17):
        for x, ch in enumerate(rows[y]):
            if 128 <= ord(ch) < 160:
                out |= set((2 * x + (k & 1), 2 * y + (k >> 1)) for k in range(4) if ord(ch) >> k & 1)
    return out


def paddle_round(rows, ball):
    """None if the cell of the point ball, and no other, is shown with
    round dots; else what is wrong."""
    cells = [(x, y) for y in range(2, 17) for x, ch in enumerate(rows[y]) if 144 <= ord(ch) < 160]
    if cells != [(ball[0] // 2, ball[1] // 2)]:
        return "round dots in the cells %s, expected in the ball's alone, %s" % (
            cells, (ball[0] // 2, ball[1] // 2))


def paddle_bats(rows):
    """The top point rows of the two bats as they are drawn: four points,
    one below the other, in the point columns 3 and 58 (None: not a whole
    bat, or other points in that column)."""
    pts = paddle_points(rows)
    out = []
    for x in (3, 58):
        col = sorted(y for px, y in pts if px == x)
        out.append(col[0] if col and col == list(range(col[0], col[0] + 4)) else None)
    return out


def paddle_ball(rows, bats=None):
    """Where the ball is drawn: the points between the bats that are not
    as the centre line alone would have them (the ball turns its point
    over, so on a point of the centre line it shows as a gap).  bats: the
    top rows of the bats as they are drawn - then the ball is looked for
    in all of the court, behind the bats too."""
    if bats is None:
        return sorted((set(p for p in paddle_points(rows) if 3 < p[0] < 58)) ^ PADDLE_NET)
    drawn = set((x, y + k) for x, y in zip((3, 58), bats) for k in range(4))
    return sorted(paddle_points(rows) ^ PADDLE_NET ^ drawn)


def paddle_court(b):
    """Check: the screen of PADDLE before the first serve.  The ball waits
    on the centre line, in an even point row 6..30, and will not fly level."""
    def fn(v, rows):
        if paddle_bats(rows) != [17, 17]:
            return "bats at point rows %s, expected both in rows 17..20:\n%s" % (
                paddle_bats(rows), Session.show(rows))
        ball = paddle_ball(rows)
        if len(ball) != 1 or ball[0][0] != 30 or not 6 <= ball[0][1] <= 30 or ball[0][1] & 1:
            return "ball at %s, expected in point column 30, an even row 6..30" % ball
        if rows[1] != chr(140) * 31 or rows[17] != chr(131) * 31:
            return "no walls"
        if any(not 128 <= ord(ch) < 160 for r in rows[2:17] for ch in r):
            return "the court is not all quarter-block characters"
        if paddle_round(rows, ball[0]):
            return paddle_round(rows, ball[0])
        if rows[0].split() != ["0", "0"]:
            return "score line %r" % rows[0]
        if v["mem"][1][b.syms["vid_blink"] - v["mem"][0]] != 0:
            return "cursor not hidden"
        st = paddle_vars(b, v)
        if (st["bx"], st["by"]) != ball[0] or st["dx"] != 1 or st["dy"] not in (-1, 1):
            return "the game's cells do not fit the screen, or the serve is level: %s" % st
    return fn


def block_cells_in(rows, p, code):
    x0 = 1 + 19 * p
    return set((x, y) for y in range(1, 17) for x in range(10) if ord(rows[y][x0 + x]) == code)


def blocks_help(b):
    """Check: the first screen of BLOCKS."""
    def fn(v, rows):
        text = [r.rstrip() for r in rows]
        if text[0] != "BLOCKS":
            return "row 0 is %r" % text[0]
        for want in ("MOVE TURN DROP", "LEFT  A D   W    S", "RIGHT J L   I    K", "CURSOR KEYS", "SPACE", "ESC"):
            if not any(want in r for r in text):
                return "%r is not on the first screen" % want
        ask = [r for r in text if r]
        if ask[-1] != "1 OR 2 PLAYERS?":
            return "the last line is %r" % ask[-1]
    return fn


def blocks_frame(b, n):
    """Check: the screen of BLOCKS for n players has n framed wells and the
    heading of the panel, and no cursor."""
    def fn(v, rows):
        for p in range(2):
            x0 = 19 * p
            lines = [rows[0][x0:x0 + 12], rows[17][x0:x0 + 12]] + [rows[y][x0] + rows[y][x0 + 11]
                                                                   for y in range(1, 17)]
            want = [chr(SHAPE["down-right"]) + chr(SHAPE["hline"]) * 10 + chr(SHAPE["down-left"]), chr(SHAPE["up-right"]) + chr(SHAPE["hline"]) * 10 + chr(SHAPE["up-left"])] + [chr(SHAPE["vline"]) * 2] * 16
            if p < n and lines != want:
                return "the frame of well %d is not complete" % (p + 1)
            if p >= n and any(ord(ch) in (SHAPE["vline"], SHAPE["hline"], SHAPE["down-left"], SHAPE["up-left"], SHAPE["down-right"], SHAPE["up-right"]) for l in lines for ch in l):
                return "one player, but there is a frame for a second well"
        if rows[1][14 - n:19] .rstrip() != "NEXT":
            return "no heading NEXT in row 1, column %d" % (14 - n)
        if v["mem"][1][b.syms["vid_blink"] - v["mem"][0]] != 0:
            return "cursor not hidden"
    return fn


def sc_paddle(b, nostall=False):
    """examples/paddle.fth, typed in and played by two.  The serve is
    random, so the game itself is watched for what holds whatever the
    serve: the ball never flies level and goes a point at a time, a key
    moves a bat one text row (two points) and no further, a ball that is
    missed gives a point, Esc ends.  What a bat does to the ball is then
    shown with the game's own STEP, typed at the prompt with the ball put
    next to a bat: back from its side, back the way it came from an end
    that it comes onto from outside (the end point or the corner next to
    it), else on past the bat to the edge of the screen, where the point
    is given."""
    g = Game(b, "paddle", "paddle.fth")
    s = g.play
    if b.cols != 31:
        return []                                   # the games are laid out for 31 columns
    s.codes = GAME_CODES["paddle"]
    blink = b.syms["vid_blink"]
    start = paddle_court(b)
    s.track = []                                    # the ball, look by look
    s.score = []

    def flight(last):
        def fn(v, rows):
            ball = paddle_ball(rows)
            if len(ball) == 1:                      # (none: the look fell into a step)
                s.track.append(ball[0])
            if paddle_vars(b, v)["dy"] not in (-1, 1):
                return "DY is %d: the ball flies level" % paddle_vars(b, v)["dy"]
            if not last:
                return None
            steps = [(c[0] - a[0], c[1] - a[1]) for a, c in zip(s.track, s.track[1:]) if a != c]
            if len(steps) < 3:
                return "the ball made %d steps in 400 ms: %s" % (len(steps), s.track)
            if any(abs(x) != 1 or abs(y) != 1 for x, y in steps):
                return "the ball does not go one point column and one point row at a time: %s" % s.track
        return fn

    def bats(left, right, what):
        def fn(v, rows):
            st = paddle_vars(b, v)
            if paddle_bats(rows) != [left, right] or st["pos"] != [left, right] or st["dir"] != [0, 0]:
                return "bats drawn at point rows %s (the game's cells: %s, to go %s), expected at %s %s" % (
                    paddle_bats(rows), st["pos"], st["dir"], [left, right], what)
        s.look("bats " + what, fn)

    def points(v, rows):
        n = [int(x) for x in rows[0].split()]
        if len(n) != 2 or sum(n) < 1 or n != paddle_vars(b, v)["pts"]:
            return "score line %r (the game's cells: %s): with the bats left alone, a ball " \
                   "should have been missed" % (rows[0], paddle_vars(b, v)["pts"])

    def ended(v, rows):
        if "ok" not in rows[0]:
            return "no ok after Esc"
        s.score = paddle_vars(b, v)["pts"]
        if [int(x) for x in re.findall(r"\d+", rows[0])] != s.score:
            return "score line %r, the game's cells %s" % (rows[0], s.score)
        if v["mem"][1][blink - v["mem"][0]] != 16:
            return "cursor not switched on again"

    drawn = [5, 17]                                 # the bats as COURT draws them at the prompt

    def step(line, what, bx, by, dx, dy, point=None):
        """Type line (it ends with BALL STEP: draw the ball, move it) on
        an empty court; then the ball must be at bx by, going dx dy.  The
        line is echoed in the text rows 1 and 2, so the ball is kept
        further down.  point: the ball is out - that player has a point
        more and there is a new serve, towards that player."""
        at = list(drawn)                            # (COURT comes before the line)
        for y, p in re.findall(r"(\d+) ([01]) POS !", line):
            drawn[int(p)] = int(y)

        def fn(v, rows):
            st = paddle_vars(b, v)
            if "ok" not in "".join(rows[:3]):
                return "no ok"
            if point is not None:
                s.score[point] += 1
                if not 6 <= st["by"] <= 30 or st["by"] & 1 or st["dy"] not in (-1, 1) or st["t"] != 30:
                    return "%s: no new serve (%s)" % (what, st)
                want = (30, st["by"], 2 * point - 1, st["dy"])
            else:
                want = (bx, by, dx, dy)
            if (st["bx"], st["by"], st["dx"], st["dy"]) != want or st["pts"] != s.score:
                return "%s: ball at %d %d going %d %d, score %s; expected at %d %d going %d %d, score %s" % (
                    (what, st["bx"], st["by"], st["dx"], st["dy"], st["pts"]) + want + (s.score,))
            ball = [p for p in paddle_ball(rows, at) if p[1] > 5]     # (not where the line was typed)
            if ball != [want[:2]]:
                return "%s: ball drawn at %s, expected at %s" % (what, ball, want[:2])
            if paddle_round(rows, want[:2]):
                return "%s: %s" % (what, paddle_round(rows, want[:2]))
        s.keys("court\\r")
        s.now += 120
        s.t(line, None, check=fn, extra=40)

    s.keys("paddle\\r")
    t0 = s.now
    s.now += 500
    s.look("PADDLE", start)
    s.picture("the game before the first serve")
    s.now = t0 + 950                                # the ball leaves a second after the serve,
    for k in range(20):                             # then it moves on every second tick, 66 ms or so
        s.look("the ball on its way", flight(k == 19))
        s.now += 20
    pic = s.picture("the game in play", moving=True)
    s.keys("s")                                     # one press: two points (a text row) down ...
    s.now += 150
    bats(19, 17, "after S")
    s.now += 450
    bats(19, 17, "half a second after S (a bat must not run on)")
    s.keys("w")
    s.now += 150
    s.keys("w")
    s.now += 150
    bats(15, 17, "after W, W")
    s.arrow("^")                                    # the cursor keys are I and K
    s.now += 150
    bats(15, 15, "after cursor up")
    s.arrow("_")
    s.now += 150
    s.keys("k")
    s.now += 150
    bats(15, 19, "after cursor down, K")
    s.keys("i")
    s.now += 150
    bats(15, 17, "after I")
    for k in range(7):                              # ... and not out of the court
        s.keys("w")
        s.now += 150
    bats(5, 17, "after seven times W")
    s.now += 3650
    s.look("points", points)
    bats(5, 17, "at the end")
    s.keys("\\e")
    s.now += 200
    s.look("Esc", ended)
    # the left bat in the point rows 17..20, the ball coming down on it
    # from the right:
    step("17 0 POS ! 5 BX ! 17 BY ! -1 DX ! 1 DY ! BALL STEP", "side of the left bat", 4, 18, 1, 1)
    step("BALL STEP", "... and on, still downwards", 5, 19, 1, 1)
    # from outside onto an end of the bat - its end point, or the corner
    # next to it (not beside the bat, but the ball's next point would be
    # the end point): back the way it came
    step("5 BX ! 16 BY ! -1 DX ! 1 DY ! BALL STEP", "top point of the left bat, from above", 4, 17, 1, -1)
    step("BALL STEP", "... and back the way it came", 5, 16, 1, -1)
    step("5 BX ! 18 BY ! -1 DX ! -1 DY ! BALL STEP", "top point of the left bat, from below", 4, 17, 1, -1)
    step("BALL STEP", "... and on, still upwards", 5, 16, 1, -1)
    step("5 BX ! 15 BY ! -1 DX ! 1 DY ! BALL STEP", "upper corner of the left bat", 4, 16, 1, -1)
    step("BALL STEP", "... and back the way it came", 5, 15, 1, -1)
    # one row higher the ball goes past: on behind the bat to the edge
    step("5 BX ! 14 BY ! -1 DX ! 1 DY ! BALL STEP", "past the left bat", 4, 15, -1, 1)
    step("BALL STEP", "... into the column of the bat", 3, 16, -1, 1)
    step("BALL STEP", "... behind it", 2, 17, -1, 1)
    step("BALL STEP", "... and on", 1, 18, -1, 1)
    step("BALL STEP", "... out on the left", 0, 0, 0, 0, point=1)
    step("17 1 POS ! 56 BX ! 22 BY ! 1 DX ! -1 DY ! BALL STEP", "lower corner of the right bat", 57, 21, -1, 1)
    step("BALL STEP", "... and back the way it came", 56, 22, -1, 1)
    step("56 BX ! 21 BY ! 1 DX ! -1 DY ! BALL STEP", "bottom point of the right bat, from below", 57, 20, -1, 1)
    step("BALL STEP", "... and back the way it came", 56, 21, -1, 1)
    # below the bat and going down: no corner, past
    step("56 BX ! 20 BY ! 1 DX ! 1 DY ! BALL STEP", "past the right bat", 57, 21, 1, 1)
    step("BALL STEP", "... into the column of the bat", 58, 22, 1, 1)
    step("BALL STEP", "... behind it", 59, 23, 1, 1)
    step("BALL STEP", "... and on", 60, 24, 1, 1)
    step("BALL STEP", "... out on the right", 0, 0, 0, 0, point=0)
    # off the bottom wall and onto a bat in one step, two tones: the bat is
    # as low as it goes, so the ball comes up onto its bottom point
    step("29 0 POS ! 5 BX ! 33 BY ! -1 DX ! 1 DY ! BALL STEP", "wall, then bat", 4, 32, 1, 1)

    def judge(res):
        # (a tone that follows another at once cuts it off: some edges of
        # the old one - two of the wall's click before the tone of the bat,
        # up to ten before the tone of a point, which comes after the
        # scores are shown - then all of the new one)
        ts = tones(s.edges)
        is_tone = lambda t, hz, ms: any(tone_fault(t[k:], hz, ms, what="") is None for k in range(0, 12, 2))
        bat = [t for t in ts if is_tone(t, 880, 20)]
        pt = [t for t in ts if is_tone(t, 220, 200)]
        if len(bat) < 7:
            return "%d tones of 880 Hz, 20 ms (ball on bat), expected the 7 of the steps at the prompt " \
                   "or more (tones: %s)" % (len(bat), [len(t) for t in ts])
        if len(pt) != sum(s.score) or len(s.score) != 2:
            return "%d tones of 220 Hz, 200 ms (a point), but the score is %s (tones: %s)" % (
                len(pt), s.score, [(len(t), round((t[0][0] - ts[0][0][0]) / 48000)) for t in ts])
        if b.default and os.path.exists(pic):
            os.makedirs(b.manual, exist_ok=True)
            shutil.copyfile(pic, os.path.join(b.manual, "paddle.png"))
        g.info.append("gamekit.fth: " + g.kit.summary(b.syms["DPP"]))
        g.info.append("paddle.fth: " + g.typing.summary(g.kit.data))
        g.info.append(codes_note("paddle", [s]))
        g.info.append("  played: serve from row %d, ball on bat %d times in the game and 7 times at the "
                      "prompt (880 Hz), final score %d : %d (as many tones of 220 Hz), %d frames checked" % (
                          s.track[0][1], len(bat) - 7, s.score[0], s.score[1], len(s.picres)))
    s.final.append(judge)
    return g


# The falling-block game (examples/blocks.fth) again, in Python.  The
# pieces come from RND, which nobody can foretell: the test plays in
# rounds.  Each round is a run from the start with the keys of all rounds
# before (the simulator repeats itself exactly), then the keys for the two
# pieces of each player that the round before has shown: the falling one
# and the next one.  The model says where the keys should put them; the
# wells on the screen are compared with the model's after every round.
BLOCK_SHAPES = [0xA965, 0x7654, 0x9654, 0x9865, 0xA954, 0x8654, 0xA654]
BLOCK_KEYS = "adwsjlik"                             # left right turn drop, for each player
BLOCK_SETS = ["adws", "jlik", "<>^_"]               # ... and the right player's cursor keys


def block_cells(t, r, x, y):
    out = []
    for k in range(4):
        n = BLOCK_SHAPES[t] >> (4 * k) & 15
        dx, dy = (n & 3) - 1, (n >> 2) - 1
        for _ in range(r & 3):
            dx, dy = -dy, dx
        out.append((x + dx, y + dy))
    return out


class BlockModel:
    def __init__(self, n=2):
        self.n = n                                  # players
        self.well = [set(), set()]
        self.rows = [0, 0]
        self.next = [None, None]                    # shapes; None: not known yet
        self.cur = [None, None]                     # [shape, turns, x, y]
        self.landings = 0
        self.cleared = 0                            # landings that completed a row

    def clone(self):
        m = BlockModel(self.n)
        m.well = [set(w) for w in self.well]
        m.rows = list(self.rows)
        m.next = list(self.next)
        m.cur = [c and list(c) for c in self.cur]
        m.landings, m.cleared = self.landings, self.cleared
        return m

    def shown(self, now, nxt):
        """The pieces that a run has shown."""
        self.cur = [[t, 0, 4, 2] for t in now]
        self.next = list(nxt)

    def fits(self, p, t, r, x, y):
        return all(0 <= cx <= 9 and 1 <= cy <= 16 and (cx, cy) not in self.well[p]
                   for cx, cy in block_cells(t, r, x, y))

    def key(self, ch):
        """One key press, as ACT in blocks.fth."""
        i = BLOCK_KEYS.index(ARROW_LETTERS.get(ch, ch))
        p, a = (i >> 2) & (self.n - 1), i & 3
        c = self.cur[p]
        if a < 2:
            if self.fits(p, c[0], c[1], c[2] + 2 * a - 1, c[3]):
                c[2] += 2 * a - 1
        elif a == 2:
            if c[0] and self.fits(p, c[0], c[1] + 1, c[2], c[3]):
                c[1] += 1
        else:
            while self.fits(p, c[0], c[1], c[2], c[3] + 1):
                c[3] += 1
            self.land(p)

    def land(self, p):
        c = self.cur[p]
        w = self.well[p]
        w.update(block_cells(*c))
        self.landings += 1
        n = 0
        for y in range(1, 17):
            if all((x, y) in w for x in range(10)):
                n += 1
                w = set((cx, cy + 1 if cy < y else cy) for cx, cy in w if cy != y)
        self.well[p] = w
        self.rows[p] += n
        self.cleared += 1 if n else 0
        self.cur[p] = None if self.next[p] is None else [self.next[p], 0, 4, 2]
        self.next[p] = None

    def height(self, p):
        return 17 - min([y for x, y in self.well[p]] + [17])

    def state(self, p, rows0):
        """How good the well of player p is: rows completed since rows0,
        then few holes, then even, then low."""
        w = self.well[p]
        tops = [min([y for x, y in w if x == c] + [17]) for c in range(10)]
        holes = sum(1 for c in range(10) for y in range(tops[c], 17) if (c, y) not in w)
        bumps = sum(abs(a - c) for a, c in zip(tops, tops[1:]))
        return (self.rows[p] - rows0) * 1000 - 40 * holes - 3 * bumps - 5 * self.height(p)

    def plan(self, p, ks=None, rows0=None):
        """Keys that put the piece of player p where it leaves the well in
        the best state - after the piece that comes next, if that one is
        known, has been put in its best place too.  ks: the set of keys to
        use (BLOCK_SETS).  Returns (state, keys)."""
        left, right, turn, drop = BLOCK_SETS[p if ks is None else ks]
        rows0 = self.rows[p] if rows0 is None else rows0
        best = None
        for turns in range(4 if self.cur[p][0] else 1):
            for shift in range(-5, 6):
                keys = turn * turns + (right if shift > 0 else left) * abs(shift) + drop
                m = self.clone()
                for ch in keys:
                    m.key(ch)
                score = m.plan(p, ks, rows0)[0] if m.cur[p] else m.state(p, rows0)
                score -= len(keys)
                if best is None or score > best[0]:
                    best = (score, keys)
        return best


class Blocks(Session):
    """examples/blocks.fth, typed in behind gamekit.fth and trails.fth (all
    three are in flash together) and played by one and by two."""

    def __init__(self, build):
        Session.__init__(self, build, "blocks")
        b = build
        f = lambda n: os.path.join(b.out, n + ".flash")
        self.kit = Typed(b, "blocks-kit", "gamekit.fth")
        self.pre = Typed(b, "blocks-pre", "trails.fth", load=f("blocks-kit"))
        self.typing = Typed(b, "blocks-typed", "blocks.fth", load=f("blocks-pre"))
        # Each file gives the user's characters its shapes.  The two that
        # both games draw with have the same codes and the same rows in
        # both files: defining them again writes nothing, and the others
        # go into places that are still blank, so no page is erased.
        self.pre.final += [expect_glyphs("trails"), flash_clean]
        self.typing.final += [expect_glyphs("trails", "blocks"), expect_erases(0), flash_clean]
        self.flash = f("blocks-typed")
        self.games = []             # the runs that play

    def game(self, name, n):
        """A run that starts the game for n players; the key that starts the
        pieces comes at the same moment in all runs."""
        s = Session(self.b, name, load=self.flash, to=self.b.syms["VTOP"])
        s.codes = GAME_CODES["blocks"]
        self.games.append(s)
        s.key_ms = 30               # a tick of the game is 40 ms, the keyboard ring holds 5 keys
        s.keys("blocks\\r")
        s.now += 900                                # the first screen
        s.keys(str(n), at=s.now + 100)
        s.now = s.now - s.key_ms + 300
        return s

    def well(self, rows, p, code):
        return block_cells_in(rows, p, code)

    def take(self, x, what):
        self.failures += ["(%s) %s" % (what, f) for f in x.failures]
        self.checks += x.checks
        self.now += x.now
        self.result = x.result
        return not x.failures

    def data(self, v):
        """The players' 16 bytes: the first of G, which is the first thing
        in the variable space."""
        a, d = v["mem"]
        g = self.b.syms["DPP"]
        return d[g - a:g + 16 - a]

    def panel(self, rows, n, y, name):
        """The number behind name in row y of the panel, or None."""
        w = rows[y][14 - n:19 if n == 2 else 31].split()
        return int(w[1]) if len(w) == 2 and w[0] == name and w[1].isdigit() else None

    def wells(self, m, seen, best=0):
        """Check: the screen is what the model m says."""
        n = m.n

        def fn(v, rows):
            f = self.data(v)
            seen["now"], seen["next"] = [f[3], f[11]], [f[4], f[12]]
            if max(seen["now"] + seen["next"]) > 6:
                return "shapes %s, next %s: not 0..6" % (seen["now"], seen["next"])
            for p in range(n):
                got = self.well(rows, p, SHAPE["box"])
                if got != m.well[p]:
                    return "well %d: settled cells %s, the model has %s" % (
                        p + 1, sorted(got - m.well[p]), sorted(m.well[p] - got))
                fall = self.well(rows, p, SHAPE["block"])
                want = block_cells(seen["now"][p], 0, 4, 0)
                if len(fall) != 4 or len(set((x - a, y - c) for (x, y), (a, c) in
                                             zip(sorted(fall), sorted(want)))) != 1:
                    return "well %d: falling piece at %s, expected shape %d" % (p + 1, sorted(fall), seen["now"][p])
                seen["fall"] = sorted(fall)
                x0, x, y = 1 + 19 * p, 14 - n - 16 * p, 2 + 2 * p
                if any(ord(rows[cy][x0 + cx]) != SHAPE["block"] for cx, cy in block_cells(seen["next"][p], 0, x, y)):
                    return "the next piece of player %d (shape %d) is not shown" % (p + 1, seen["next"][p])
                if self.panel(rows, n, 11 + 2 * p, "ROWS") != m.rows[p]:
                    return "rows of player %d: row %d is %r, the model has %d" % (
                        p + 1, 11 + 2 * p, rows[11 + 2 * p][12:].rstrip(), m.rows[p])
            want = [("SPEED", 7, min(9, 1 + sum(m.rows) // 8))]
            if n == 1:
                want += [("PIECES", 9, m.landings + 1), ("BEST", 13, max(best, m.rows[0]))]
            for name, y, num in want:
                if self.panel(rows, n, y, name) != num:
                    return "row %d of the panel is %r, expected %s %d" % (y, rows[y][12:].rstrip(), name, num)
        return fn

    def play(self, n, m, seen, name, bursts, last):
        """One run for n players: the keys of bursts, then the screen against
        the model.  last: with pictures, the tones, pause and Esc; for one
        player a second game after that, which must show the best."""
        b = self.b
        s = self.game(name, n)
        s.pins = last
        for keys in bursts:
            s.press(keys)
            s.now += 180                            # the drop, the rows, the next piece
        s.now += 100
        pic = s.picture("the game in play", moving=True) if last else None
        s.look("after %d pieces" % len(bursts), self.wells(m, seen))
        if last:
            s.picture("the wells after %d pieces" % len(bursts), moving=True)
            if n == 1:
                # --- Space halts the game, any key lets it go on -----------
                def halted(v, rows):
                    if rows[17][13:18] != "PAUSE":
                        return "no PAUSE in row 17 after Space"
                    seen["halt"] = sorted(self.well(rows, 0, SHAPE["block"]))

                def still(v, rows):
                    if sorted(self.well(rows, 0, SHAPE["block"])) != seen["halt"] or rows[17][13:18] != "PAUSE":
                        return "the piece moved while the game was halted"

                def goes(v, rows):
                    f = sorted(self.well(rows, 0, SHAPE["block"]))
                    if rows[17][13:18] != "     ":
                        return "PAUSE still shown after a key"
                    if len(f) != 4 or f == seen["halt"] or [x for x, y in f] != [x for x, y in seen["halt"]]:
                        return ("the piece was at %s when the game was halted, and is at %s after a key: it "
                                "should only have fallen" % (seen["halt"], f))
                s.keys(" ")
                s.now += 100
                s.look("Space", halted)
                s.now += 900
                s.look("0.9 s later", still)
                s.keys("d")                         # (the key that ends the pause moves nothing)
                s.now += 700
                s.look("after a key", goes)
            s.keys("\\e")
            s.now += 200
            s.look("Esc", lambda v, rows: None if "ok" in rows[16] else "no ok after Esc")
            if n == 1:
                # --- the best is kept for the next game ----------------------
                s.keys("blocks\\r")
                s.now += 900
                s.keys("1")
                s.now += 300
                s.look("a second game", self.wells(BlockModel(1), {}, best=m.rows[0]))
                s.keys("\\e")
                s.now += 200

            def judge(res):
                ts = tones(s.edges, gap_ms=20)
                row = [t for t in ts if tone_fault(t[-120:], 1500, 40, what="") is None]
                blip = [t for t in ts if tone_fault(t, 200, 15, what="") is None]
                if len(ts) != m.landings or len(row) != m.cleared or len(blip) != m.landings - m.cleared:
                    return ("%d tones, %d of them 200 Hz blips and %d ending with 40 ms of 1500 Hz; the "
                            "model has %d landings, %d of them with a row"
                            % (len(ts), len(blip), len(row), m.landings, m.cleared))
                if b.default and os.path.exists(pic):
                    os.makedirs(b.manual, exist_ok=True)
                    shutil.copyfile(pic, os.path.join(b.manual, "blocks%d.png" % n))
            s.final.append(judge)
        s.run()
        return self.take(s, name)

    def rounds(self, n):
        """Play until player 1 has completed a row.  Returns the model and
        the keys, or None."""
        m, seen = BlockModel(n), {}
        # the right player's keys: letters and cursor keys
        other = ["lk", "<<<^_", "llllk", "ijk", "<<<<<_", "ii>>>k", "_", "jjk"]
        bursts, rounds = [], 0
        if not self.play(n, m, seen, "blocks%d-round0" % n, bursts, False):
            return None
        while True:
            m.shown(seen["now"], seen["next"])
            for _ in range(2):                      # the falling piece, then the next one
                for p in range(n):
                    if p == 1:
                        keys = other[len(bursts) // 2 % len(other)]
                    else:                           # (one player: with each of the three sets of keys)
                        keys = m.plan(0, len(bursts) % 3 if n == 1 else 0)[1]
                    for ch in keys:
                        m.key(ch)
                    bursts.append(keys)
            rounds += 1
            last = m.rows[0] >= 1 or rounds == 10
            if max(m.height(0), m.height(1)) > 11 or (last and m.rows[0] < 1):
                self.failures.append("%d players: the test found no way to complete a row in %d pieces: %s"
                                     % (n, len(bursts), " ".join(bursts)))
                return None
            if not self.play(n, m, seen, "blocks%d-round%d" % (n, rounds), bursts, last):
                return None
            if last:
                return m, bursts, rounds

    def run(self, extra_args=()):
        b = self.b
        for t in (self.kit, self.pre, self.typing):
            t.run()
            if not self.take(t, "typing " + t.name):
                return self
        blink = b.syms["vid_blink"]

        # --- the first screen; Esc leaves; the speed ---------------------------
        s = Session(b, "blocks-start", load=self.flash, to=b.syms["VTOP"])
        s.keys("blocks\\r")
        s.now += 900
        s.look("BLOCKS", blocks_help(b))
        pic = s.picture("the first screen")
        s.keys("\\e")
        s.now += 200
        s.look("Esc on the first screen",
               lambda v, rows: None if ["1", "OR", "2", "PLAYERS?", "ok"] in [r.split() for r in rows]
               and v["mem"][1][blink - v["mem"][0]] == 16 else "BLOCKS did not end, or the cursor is off")
        s.page()
        s.t("1 n ! 0 p ! g 16 0 fill spd .", " 1 ok")
        s.t("7 g 5 + c! spd . 8 g 5 + c! spd .", " 1 2 ok")
        s.t("2 n ! 30 g 5 + c! 34 g 13 + c! spd . 200 g 5 + c! spd .", " 9 9 ok")
        s.keys("blocks\\r")
        s.now += 900
        s.keys("2")
        s.now += 300
        s.look("the wells for two", blocks_frame(b, 2))
        s.picture("the wells for two", moving=True)
        s.keys("\\e")
        s.now += 200
        s.keys("blocks\\r")
        s.now += 900
        s.keys("1")
        s.now += 300
        s.look("the well for one", blocks_frame(b, 1))
        s.keys("\\e")
        s.now += 200
        s.run()
        if not self.take(s, "start"):
            return self
        if b.default and os.path.exists(pic):
            os.makedirs(b.manual, exist_ok=True)
            shutil.copyfile(pic, os.path.join(b.manual, "blocks-help.png"))

        # --- rounds: one player, then two --------------------------------------
        one = self.rounds(1)
        two = one and self.rounds(2)
        if not two:
            return self

        # --- only drops, until a well is full -----------------------------------
        lost = {}
        for n in (1, 2):
            e = self.game("blocks%d-end" % n, n)
            for k in range(16):
                e.keys("sk"[:n])
                e.now += 240
            e.now += 300

            def over(v, rows, n=n):
                f = self.data(v)
                dead = [f[7], f[15]][:n]
                if sorted(dead) != [0, 1][2 - n:]:
                    return "after 16 drops each, the 'well is full' bytes are %s" % dead
                p = dead.index(1)
                if n == 2 and "%d WINS" % (2 - p) not in rows[15]:
                    return "well %d is full, but row 15 is %r" % (p + 1, rows[15])
                if n == 1 and rows[15][13:].rstrip() != "THE END":
                    return "the well is full, but row 15 is %r" % rows[15]
                if not any(y <= 3 for x, y in self.well(rows, p, SHAPE["box"])):
                    return "well %d is said to be full, but nothing is near its top" % (p + 1)
                if "ok" not in rows[16]:
                    return "the game did not end"
                if v["mem"][1][blink - v["mem"][0]] != 16:
                    return "cursor not switched on again"
                lost[n] = p + 1
            e.look("16 drops each", over)
            e.run()
            if not self.take(e, "last run, %d players" % n):
                return self
        t = self.typing
        self.info.append("gamekit.fth: " + self.kit.summary(b.syms["DPP"]))
        self.info.append("blocks.fth: " + t.summary(self.pre.data))
        self.info.append("  with gamekit.fth and trails.fth saved before it: %d bytes of flash and %d of "
                         "data space taken, %d and %d free"
                         % (t.result_fcp - b.ftop, t.data - b.syms["DPP"],
                            0x4000 - 8 - t.result_fcp, b.syms["VTOP"] - 36 - t.data))
        self.info.append(codes_note("blocks", self.games))
        for n, (m, bursts, rounds) in ((1, one), (2, two)):
            self.info.append("  %d player%s: %d pieces placed by keys in %d rounds (%s), %s completed, "
                             "screen as in the model%s; then drops until %s was full"
                             % (n, "s" if n > 1 else "", len(bursts), rounds, " ".join(bursts),
                                "%d + %d rows" % tuple(m.rows) if n > 1 else "%d row(s)" % m.rows[0],
                                "" if n > 1 else "; Space halted the game; the next game showed the best",
                                "well %d" % lost[n] if n > 1 else "the well"))
        return self


def sc_blocks(b, nostall=False):
    return Blocks(b) if b.cols == 31 else []


# The trail duel (examples/trails.fth).  Nothing in it is left to chance:
# heads that are not steered meet in the middle (a draw); a left head that
# turns up runs into the wall long before the right one, which goes
# straight on, can reach anything.
def trails_field(b, score):
    """Check: the screen of TRAILS at the start of a round."""
    def fn(v, rows):
        wall = chr(143)
        if rows[1] != wall * 31 or rows[17] != wall * 31:
            return "no wall along rows 1 and 17"
        if any(rows[y][0] != wall or rows[y][30] != wall for y in range(2, 17)):
            return "no wall along columns 0 and 30"
        inside = dict(((x, y), ord(rows[y][x])) for y in range(2, 17) for x in range(1, 30) if rows[y][x] != " ")
        if inside != {(5, 9): SHAPE["ball"], (25, 9): SHAPE["ring"]}:
            return "inside the wall: %s, expected only the heads at (5, 9) and (25, 9)" % inside
        if rows[0].split() != score:
            return "score line %r, expected %s" % (rows[0], " ".join(score))
        if v["mem"][1][b.syms["vid_blink"] - v["mem"][0]] != 0:
            return "cursor not hidden"
    return fn


def sc_trails(b, nostall=False):
    """examples/trails.fth, typed in behind gamekit.fth and played by two."""
    if b.cols != 31:
        return []                                   # the games are laid out for 31 columns
    g = Game(b, "trails", "trails.fth")
    s = g.play
    s.codes = GAME_CODES["trails"]
    blink = b.syms["vid_blink"]
    s.key_ms = 150
    seen = {}

    def trail(rows, code):
        return sorted(cells_with(rows, code))

    def ended(v, rows):
        if rows[0].split() != ["0", "ok", "0"]:
            return "row 0 after Esc is %r" % rows[0]
        if v["mem"][1][blink - v["mem"][0]] != 16:
            return "cursor not switched on again"

    def draw(v, rows):
        if trail(rows, SHAPE["block"]) != [(x, 9) for x in range(5, 15)] or trail(rows, SHAPE["box"]) != [(x, 9) for x in range(16, 26)]:
            return "trails %s and %s: both should lead straight to the middle" % (trail(rows, SHAPE["block"]), trail(rows, SHAPE["box"]))
        if trail(rows, SHAPE["cross"]) != [(15, 9)] or trail(rows, SHAPE["ball"]) + trail(rows, SHAPE["ring"]):
            return "no cross where the heads met, or a head left"
        if rows[0].split() != ["0", "0"]:
            return "score line %r after a draw" % rows[0]

    def steered(v, rows):
        left, right = trail(rows, SHAPE["block"]), trail(rows, SHAPE["box"])
        up = [(x, y) for x, y in left if y < 9]
        if not up or len(set(x for x, y in up)) != 1 or trail(rows, SHAPE["ball"]) != [(up[0][0], min(y for x, y in up) - 1)]:
            return "the left head should be on its way up after W: trail %s, head %s" % (left, trail(rows, SHAPE["ball"]))
        if any(x > 25 for x, y in right) or trail(rows, SHAPE["cross"]):
            return "the right head went back after L, or something crashed: %s" % right
        seen["down"] = [c for c in right + trail(rows, SHAPE["ring"]) if c[1] > 9]

    def crashed(v, rows):
        cross = trail(rows, SHAPE["cross"])
        if len(cross) != 1 or cross[0][1] != 1 or not 5 <= cross[0][0] <= 9:
            return "crosses at %s, expected one in the wall above the left player's trail" % cross
        if rows[0].split() != ["0", "1"]:
            return "score line %r, expected a point for the right player" % rows[0]
        head = trail(rows, SHAPE["ring"])
        down = [c for c in trail(rows, SHAPE["box"]) + head if c[1] > 9]
        if len(head) != 1 or len(down) < 2 or len(set(x for x, y in down)) != 1:
            return "the right head should be on its way down after cursor down: trail %s, head %s" % (
                trail(rows, SHAPE["box"]), head)

    def won(v, rows):
        if rows[0].split() != ["0", "2", "WINS", "ok", "5"]:
            return "row 0 at the end of the match is %r" % rows[0]
        if v["mem"][1][blink - v["mem"][0]] != 16:
            return "cursor not switched on again"

    # --- Esc during the first round ---------------------------------------
    s.keys("trails\\r")
    s.now += 300
    s.look("TRAILS", trails_field(b, ["0", "0"]))
    s.picture("the field before the first step")
    s.keys("\\e")
    s.now += 900                                    # (Esc is seen when the time to get ready is over)
    s.look("Esc", ended)
    # --- a match: a draw, then five rounds that the left player loses ------
    s.keys("trails\\r")
    r = s.now                                       # the round begins (and takes 800 + 1455 + 1200 ms)
    s.now = r + 800 + 1455 + 600
    s.look("round 1, nobody steers", draw)
    r += 3500
    s.now = r + 300
    s.look("round 2", trails_field(b, ["0", "0"]))
    for k in range(4):                              # W: the left head turns up
        s.keys("w", at=r + 900 + 150 * k)
    s.keys("l", at=r + 1500)                        # L: straight back, not obeyed
    s.now = r + 1750
    s.look("round 2, after W and L", steered)
    pic = s.picture("the game in play", moving=True)
    s.arrow("_")                                    # cursor down: the right head turns down
    s.now = r + 800 + 1650 + 500
    s.look("round 2, the left head has crashed", crashed)
    s.now = r + 3500
    s.keys("w" * 96)                                # rounds 3..6: W all the time
    s.now += 600
    s.look("the match", won)

    def judge(res):
        ts = tones(s.edges)
        go = [t for t in ts if tone_fault(t, 660, 100, what="") is None]
        crash = [t for t in ts if tone_fault(t, 110, 400, what="") is None]
        if len(go) != 7 or len(crash) != 6 or len(ts) != 13:
            return ("%d tones, %d of 660 Hz, 100 ms (a round begins) and %d of 110 Hz, 400 ms (a crash); "
                    "expected 7 and 6" % (len(ts), len(go), len(crash)))
        if b.default and os.path.exists(pic):
            os.makedirs(b.manual, exist_ok=True)
            shutil.copyfile(pic, os.path.join(b.manual, "trails.png"))
        g.info.append("trails.fth: " + g.typing.summary(g.kit.data))
        g.info.append(codes_note("trails", [s]))
        g.info.append("  played: Esc; then a match - a draw in the middle, a round with W, L (not obeyed) and "
                      "cursor down, four more that the left head ends in the wall: 0 : 5, 2 WINS; "
                      "%d frames checked" % len(s.picres))
    s.final.append(judge)
    return g


# The cave (examples/cave.fth).  The gaps of the rock come from RND, so a
# flight is watched for what holds whatever they are: the cave is made of
# air and of columns of rock as the file says, nine apart, the bat is drawn
# where the game's cells say it is, it falls when left alone and rises
# after a key, something ends the flight.  What a tick does is then shown
# with the game's own words at the prompt, where nothing is left to
# chance, against the flight of the bat in Python.
CAVE_X = 6                                          # the bat's column
CAVE_GAP = 5                                        # rows of a gap


def cave_vars(b, v):
    """The cells of the cave game, read from a dump: G and T of gamekit.fth
    are the first of the data space (the fifth and sixth cell of G are the
    points and a copy of the best flight), Y VY GAP HIGH come next."""
    a, d = v["mem"]
    o = b.syms["DPP"] - a
    n = [int.from_bytes(d[o + 4 * k:o + 4 * k + 4], "little", signed=True) for k in range(11)]
    return {"pts": n[4], "best": n[5], "t": n[6], "y": n[7], "vy": n[8], "gap": n[9], "high": n[10]}


def cave_column(g, half):
    """The 17 codes of a column of rock, rows 1..17: the gap begins in row
    g; half 0 is the left half of the column, 1 the right one."""
    return [143] * (g - 2) + [CAVE_HANG + half] + [32] * CAVE_GAP + [CAVE_STAND + half] + [143] * (12 - g)


def cave_bat(y, vy):
    """Where the bat is drawn and with what: {(column, row): code}.  y is
    its height in sixteenths of a row, vy its speed (rising: wings down)."""
    row, q = y >> 4, y >> 2 & 3
    c = 144 + q + (6 if vy < 0 else 0)
    cells = {(CAVE_X, row): c}
    if q > 1:
        cells[(CAVE_X, row + 1)] = c + 2
    return cells


def cave_parse(rows):
    """The cave on a screen: (bat, rocks, None), or (None, None, what is
    wrong).  bat: {(x, y): code} of all cells that show a part of the bat;
    rocks: [(column of the left half, top row of the gap)], from the left.
    A cell with the bat in it may hide anything (the bat is drawn where it
    has crashed)."""
    bat = dict(((x, y), ord(ch)) for y in range(1, 18) for x, ch in enumerate(rows[y]) if 144 <= ord(ch) <= 155)
    fits = []
    for x in range(31):
        col = [ord(rows[y][x]) for y in range(1, 18)]
        seen = [k for k in range(17) if (x, k + 1) not in bat]
        rock = [(g, h) for g in range(3, 12) for h in (0, 1) if all(col[k] == cave_column(g, h)[k] for k in seen)]
        air = all(col[k] == 32 if 0 < k < 16 else col[k] in (CAVE_FLOOR if k else CAVE_ROOF) for k in seen)
        if not rock and not air:
            return None, None, "column %d is neither air nor a column of rock with a gap of %d rows: %s" % (
                x, CAVE_GAP, " ".join("%d" % c for c in col))
        fits.append([] if air and not rock else rock)
    halves = {}
    for x, rock in enumerate(fits):
        if len(rock) > 1:                           # the bat hides the rock's end: the other half says what it is
            rock = [(g, h) for g, h in rock if (g, 1 - h) in (fits[x + 1 - 2 * h] if 0 <= x + 1 - 2 * h < 31 else [])]
        if len(rock) > 1:
            return None, None, "column %d: cannot tell what rock it is" % x
        for g, h in rock:
            halves.setdefault((x - h, g), set()).add(h)
    rocks = sorted(halves)
    for x, g in rocks:
        if halves[(x, g)] != set(h for h in (0, 1) if 0 <= x + h <= 30):
            return None, None, "the column of rock at %d has not its two halves side by side" % x
    for (x0, g0), (x1, g1) in zip(rocks, rocks[1:]):
        if x1 - x0 != 9 or abs(g1 - g0) > 3:
            return None, None, "columns of rock at %s: they should be 9 columns apart, and the gap of one at " \
                               "most 3 rows higher or lower than that of the one before" % rocks
    return bat, rocks, None


def cave_look(b, v, rows):
    """A look at a flight: (state, None), or (None, what is wrong - also
    when the look fell into a tick, which shows for a moment a cave that
    has moved and a bat or a column 30 that have not yet).  state: the
    game's cells and "rocks" as cave_parse gives them."""
    st = cave_vars(b, v)
    bat, rocks, err = cave_parse(rows)
    if err:
        return None, err
    if bat != cave_bat(st["y"], st["vy"]):
        return None, "the bat is drawn in %s; with Y %d and VY %d it should be %s" % (
            bat, st["y"], st["vy"], cave_bat(st["y"], st["vy"]))
    m = re.match(r" {7}(\d+) +(?:ok +)?BEST +(\d+)(?: ok)? *$", rows[0])
    if not m or [int(x) for x in m.groups()] != [st["pts"], st["best"]] or st["high"] != st["best"]:
        return None, "row 0 is %r; the game's cells have %d points, the best flight %d (HIGH: %d)" % (
            rows[0], st["pts"], st["best"], st["high"])
    st["rocks"] = rocks
    return st, None


def cave_flying(b, found):
    """Check for a look at CAVE soon after its start, when only the screen
    is known: found gets None if it shows the cave, one column of rock on
    its way, the bat in its column and no points, else what is wrong.  A
    look may fall into a tick, so several are taken and one must be good."""
    def fn(v, rows):
        bat, rocks, err = cave_parse(rows)
        if not err and (not bat or any(x != CAVE_X or not 5 < y < 11 for x, y in bat) or len(rocks) != 1):
            err = "the bat in %s, rock at %s" % (bat, rocks)
        if not err and not re.match(r" {7}0 +BEST +0 *$", rows[0]):
            err = "row 0 is %r" % rows[0]
        if not err and v["mem"][1][b.syms["vid_blink"] - v["mem"][0]] != 0:
            err = "cursor not hidden"
        found.append(err)
    return fn


class CaveModel:
    """The flight of the bat and the cave, tick by tick, as cave.fth has
    them; for ticks that are run at the prompt, where each one moves the
    cave by a column of air or leaves it where it is."""

    def __init__(self, best=0):
        self.y, self.vy, self.gap = 128, -6, 7
        self.cols = {}                              # x: (gap, half) of the columns that are rock
        self.pts, self.best, self.hit, self.ticks = 0, best, False, 0

    def rock(self, half):
        self.cols[30] = (self.gap, half)

    def tick(self, world, flap=False):
        if flap:
            self.vy = -6
        if world:
            self.cols = dict((x - 1, c) for x, c in self.cols.items() if x > 0)
        self.vy = min(self.vy + 1, 4)
        self.y += self.vy
        for x, row in cave_bat(self.y, self.vy):
            g = self.cols[x][0] if x in self.cols else None
            if row < 2 or row > 16 or (g is not None and not g <= row < g + CAVE_GAP):
                self.hit = True
        if world and 4 in self.cols and 5 not in self.cols:
            self.pts += 1
            self.best = max(self.best, self.pts)
        self.ticks += 1

    def rocks(self):
        return sorted(set((x - h, g) for x, (g, h) in self.cols.items()))


def sc_cave(b, nostall=False):
    """examples/cave.fth, typed in behind gamekit.fth and played."""
    if b.cols != 31:
        return []                                   # the games are laid out for 31 columns
    g = Game(b, "cave", "cave.fth")
    s = g.play
    s.codes = GAME_CODES["cave"]
    blink = b.syms["vid_blink"]
    seen = []                                       # the looks at flights: (state or None, error)
    note = {}

    def watch(v, rows):
        seen.append(cave_look(b, v, rows))
        if v["mem"][1][blink - v["mem"][0]] != 0:
            return "cursor not hidden"

    def looks(n, step=30):
        """n looks at the flight: their places in seen.  Some may fall
        into a tick; good() sorts them out."""
        first = note.setdefault("looks", 0)
        note["looks"] += n
        for k in range(n):
            s.look("the flight", watch)
            s.now += step - 5
        return first, first + n

    def good(span, least):
        st = [x[0] for x in seen[span[0]:span[1]] if x[0]]
        if len(st) < least:
            return None, "only %d of %d looks at the flight show a cave and a bat as they should be; the " \
                         "others: %s" % (len(st), span[1] - span[0],
                                         " / ".join(sorted(set(x[1] for x in seen[span[0]:span[1]] if x[1]))))
        return st, None

    def ended(what, best=None):
        def fn(v, rows):
            st = cave_vars(b, v)
            if not re.match(r" {7}\d+ +ok +BEST +%d *$" % st["high"], rows[0]):
                return "%s: row 0 is %r, expected the points, ok and BEST %d" % (what, rows[0], st["high"])
            if v["mem"][1][blink - v["mem"][0]] != 16:
                return "%s: cursor not switched on again" % what
            if best is not None and st["high"] != note.get(best):
                return "%s: the best flight is %d, it was %s" % (what, st["high"], note.get(best))
        return fn

    # --- the first screen: ENTER at the prompt, nothing moves ----------------
    def first(v, rows):
        st, err = cave_look(b, v, rows)
        if err:
            return err
        if (st["y"], st["vy"], st["gap"], st["t"], st["pts"], st["rocks"]) != (128, -6, 7, 17, 0, []):
            return "ENTER leaves the bat at %d going %d, GAP %d, T %d, %d points and rock at %s" % (
                st["y"], st["vy"], st["gap"], st["t"], st["pts"], st["rocks"])
        if v["mem"][1][blink - v["mem"][0]] != 0:
            return "cursor not hidden"
        note["roof"] = len(set(rows[1])) > 1 and len(set(rows[17])) > 1
    s.t("page enter", None, check=first, extra=300)
    s.picture("the cave before the flight")
    s.t("page 1 cursor", "ok", shown="")

    # --- a flight: the bat left alone, then the three keys -------------------
    s.keys("cave\\r")
    t0 = s.now
    s.now = t0 + 200
    alone = looks(20)                               # 0.6 s: eleven ticks or so

    def falls(v, rows):
        st, err = good(alone, 12)
        if err:
            return err
        ys = [x["y"] for x in st]
        if st[0]["vy"] >= 0 or min(ys) >= ys[0]:
            return "the flight should begin with the bat rising: Y %s" % ys
        if st[-1]["vy"] < 2 or ys[-1] < min(ys) + 4:
            return "after 0.7 s without a key the bat should be falling: Y %s, VY %d" % (ys, st[-1]["vy"])
        if any(c - a > 3 * 4 or a - c > 3 * 6 for a, c in zip(ys, ys[1:])):     # (a look or two may be missing)
            return "the bat jumps: Y %s" % ys
        if any(len(x["rocks"]) != 1 or not 4 <= x["rocks"][0][1] <= 10 for x in st):
            return "one column of rock should be on its way, its gap in a row from 4 to 10: %s" % [
                x["rocks"] for x in st]
        xs = [x["rocks"][0][0] for x in st]
        if any(not 0 <= a - c <= 1 for a, c in zip(xs, xs[1:])) or not 3 <= xs[0] - xs[-1] <= 7:
            return "the rock should come nearer, a column at a time, every second tick: at %s" % xs
    s.look("the bat falls", falls)
    flaps = []                                      # when the keys were pressed, ms
    for key, name in ((" ", "space"), ("w", "W"), ("^", "cursor up")):
        before = looks(2, 20)
        flaps.append(s.now)
        s.press(key)
        s.now += 170                                # (the key is seen in the next tick; the bat rises for six)
        after = looks(5, 25)

        def rises(v, rows, before=before, after=after, name=name):
            st0, err0 = good(before, 1)
            st1, err1 = good(after, 3)
            if err0 or err1:
                return err0 or err1
            if any(x["vy"] >= 0 for x in st1) or st1[-1]["y"] >= st0[-1]["y"] - 3:
                return "%s should make the bat rise: Y %d and VY %d before, then Y %s, VY %s" % (
                    name, st0[-1]["y"], st0[-1]["vy"], [x["y"] for x in st1], [x["vy"] for x in st1])
        s.look("the bat rises after " + name, rises)
        s.now += 200
    snap = os.path.join(b.out, "%s-%d.png" % (s.name, len(s.snaps)))
    s.snap(True, "the game in play")
    # --- ... and left alone again it hits something ---------------------------
    s.now = t0 + 6000
    lost = looks(3, 100)

    def crashed(v, rows):
        st, err = good(lost, 3)
        if err:
            return err
        if len(set((x["y"], x["t"], x["pts"]) for x in st)) != 1:
            return "the flight should be over, but the game goes on: %s" % st
        if st[0]["pts"] > 2 or st[0]["best"] != st[0]["pts"]:
            return "%d points and the best flight %d: no more than two columns were to be passed, " \
                   "and it was the first flight" % (st[0]["pts"], st[0]["best"])
        note["pts"], note["y"] = st[0]["pts"], st[0]["y"]
    s.look("the flight is over", crashed)
    s.picture("the cave after the flight")
    # --- any key: a new flight, with the best one shown; Esc ends it --------------
    s.keys("x")
    s.now += 350
    again = looks(3)

    def anew(v, rows):
        st, err = good(again, 1)
        if err:
            return err
        if st[0]["pts"] != 0 or st[0]["best"] != note.get("pts") or not 100 < st[0]["y"] < 130 or \
                len(st[0]["rocks"]) != 1 or st[0]["rocks"][0][0] < 25:
            return "after a key a new flight should have begun, with the best one shown: %s" % st[0]
    s.look("a new flight", anew)
    s.keys("\\e")
    s.now += 250
    s.look("Esc during a flight", ended("Esc during a flight", "pts"))
    # --- a flight without a key, and Esc as the key after it -------------------
    s.keys("cave\\r")
    t1 = s.now
    s.now = t1 + 4000
    over = looks(2, 100)
    s.keys("\\e")
    s.now += 250

    def left(v, rows):
        st, err = good(over, 2)
        if err:
            return err
        if st[0]["y"] != st[1]["y"] or st[0]["y"] < 200:
            return "a bat that is left alone should have fallen to the floor or onto rock: Y %d, then %d" % (
                st[0]["y"], st[1]["y"])
        note["high"] = max(note.get("pts", 0), st[0]["pts"])
        return ended("Esc after a flight", "high")(v, rows)
    s.look("Esc after a flight", left)

    # --- single ticks at the prompt, against the model -------------------------
    # nb: n ticks in which the cave stands (T is odd in each); wb: n ticks,
    # each moves the cave by a column of air; up: n ticks with a beat of
    # the wings before each.  All say HIT if the bat has hit something.
    s.page()
    s.t(": nb 0 swap 0 do 4 t ! beat or loop if .\" HIT\" then ;")
    s.t(": wb 0 swap 0 do 3 t ! beat or loop if .\" HIT\" then ;")
    s.t(": up 0 swap 0 do flap 4 t ! beat or loop if .\" HIT\" then ;")
    points = []                                     # when a tick at the prompt gave a point, ms

    def model(line):
        """What a line of ENTER, n GAP !, k ROCK, FLAP, n NB, n WB, n UP
        should leave."""
        m = CaveModel(note.get("model", 0))
        w = line.split()
        for k, x in enumerate(w):
            if x == "gap":
                m.gap = int(w[k - 1])
            elif x == "rock":
                m.rock(int(w[k - 1]))
            elif x == "flap":
                m.vy = -6
            elif x in ("nb", "wb", "up"):
                for _ in range(int(w[k - 1])):
                    m.tick(x == "wb", x == "up")
        return m

    def prompt(line, what):
        """Type such a line and hold the screen and the game's cells
        against the model."""
        m = model(line)
        note["model"] = m.best
        if m.pts:
            points.append(s.now)

        def fn(v, rows):
            st = cave_vars(b, v)
            bat, rocks, err = cave_parse(rows)
            if err:
                return "%s: %s" % (what, err)
            best = max(m.best, note.get("high", 0))
            if (st["y"], st["vy"], st["pts"], st["high"]) != (m.y, m.vy, m.pts, best):
                return "%s: after %d ticks the bat is at %d going %d, with %d points, best %d; expected at %d " \
                       "going %d, %d points, best %d" % (what, m.ticks, st["y"], st["vy"], st["pts"], st["high"],
                                                         m.y, m.vy, m.pts, best)
            if bat != cave_bat(m.y, m.vy) or rocks != m.rocks():
                return "%s: the bat is drawn in %s and there is rock at %s; expected %s and %s" % (
                    what, bat, rocks, cave_bat(m.y, m.vy), m.rocks())
            want = " {7}%d +BEST +%d%s ok *$" % (m.pts, best, "HIT" if m.hit else "")
            if not re.match(want, rows[0]):
                return "%s: row 0 is %r, expected %d, BEST %d and %s" % (
                    what, rows[0], m.pts, best, "HIT" if m.hit else "no HIT")
        s.t(line, None, check=fn, extra=250 + 5 * m.ticks)
        return m

    def last(line, kind, n, what, hit):
        """Two lines: line with n - 1 ticks of that kind at its end, which
        the bat must get through, and with n, where it hits something
        (hit) or gets a point.  n is what the model says, and the number
        given is there for the reader."""
        z = [k for k in range(1, 60) if model("%s %d %s" % (line, k, kind)).hit or
             model("%s %d %s" % (line, k, kind)).pts][0]
        assert z == n, (what, z)
        a = prompt("%s %d %s" % (line, n - 1, kind), what + ", a tick before")
        z = prompt("%s %d %s" % (line, n, kind), what)
        assert not a.hit and not a.pts and z.hit == hit and z.pts == (not hit), what
        return z

    prompt("enter 10 nb", "ten ticks")
    prompt("enter 10 nb flap 4 nb", "a beat of the wings")
    last("enter", "nb", 46, "down to the floor", True)
    last("enter", "up", 20, "up to the roof", True)
    # a column of rock, drawn half by half as COLUMN does, comes up to the
    # bat: its left half is in the bat's column after 24 ticks, its right
    # half after 25.  Through the gap, and when the rock is two columns
    # behind the bat, the point:
    last("enter 8 gap ! 0 rock 1 wb 1 rock", "wb", 26, "through the gap", False)
    # onto the rock that stands on the floor, and, after a beat of the
    # wings, onto the one that hangs from the roof
    last("enter 3 gap ! 0 rock 1 wb 1 rock", "wb", 23, "onto the standing rock", True)
    last("enter 11 gap ! 0 rock 1 wb 1 rock 13 wb flap", "wb", 10, "onto the hanging rock", True)
    prompt("enter", "the best flight is kept")

    def judge(res):
        ts = [(t[0][0] / 48000.0, t) for t in tones(s.edges)]
        is_tone = lambda t, hz, ms: tone_fault(t, hz, ms, what="") is None
        flap = [at for at, t in ts if is_tone(t, 880, 20) and at < t0 + 6000]
        if len(flap) != 3 or any(not 0 <= at - key < 90 for at, key in zip(flap, flaps)):
            return "tones of 880 Hz, 20 ms at %s ms; expected one within 90 ms after each of the three keys, " \
                   "at %s ms" % (["%.0f" % at for at in flap], ["%.0f" % at for at in flaps])
        crash = [at for at, t in ts if is_tone(t, 110, 400)]
        if len(crash) != 2 or not t0 < crash[0] < t0 + 5500 or not t1 < crash[1] < t1 + 3400:
            return "tones of 110 Hz, 400 ms (the flight is over) at %s ms; expected one in each of the two " \
                   "flights that were not ended with Esc" % ["%.0f" % at for at in crash]
        pt = [at for at, t in ts if is_tone(t, 1760, 30)]
        if len([at for at in pt if at < t1]) != note.get("pts") or \
                len([at for at in pt if at > points[0]]) != len(points) or len(pt) != note["pts"] + 1:
            return "tones of 1760 Hz, 30 ms (a point) at %s ms; expected %s in the first flight and one for " \
                   "the point at the prompt" % (["%.0f" % at for at in pt], note.get("pts"))
        if not note.get("roof"):
            return "roof and floor of the first screen have no rough edge"
        if b.default and os.path.exists(snap):
            os.makedirs(b.manual, exist_ok=True)
            shutil.copyfile(snap, os.path.join(b.manual, "cave.png"))
        g.info.append("cave.fth: " + g.typing.summary(g.kit.data))
        g.info.append(codes_note("cave", [s]))
        g.info.append("  played: %d of %d looks at the flights fell into a tick; three keys, three beats of the "
                      "wings (880 Hz); the first flight ended with %d points at Y %d (110 Hz), the best flight "
                      "was %d; at the prompt the bat hit floor, roof and both rocks and got through a gap "
                      "(1760 Hz); %d frames checked" % (
                          sum(1 for x in seen if not x[0]), len(seen), note["pts"], note["y"], note["high"],
                          len(s.picres)))
    s.final.append(judge)
    return g


def colon_words(name):
    """The names of the colon words of a source file in ../examples."""
    return [l.split()[1] for l in fth_lines(name)[0] if l.startswith(": ")]


SEE_ROWS = 3                                        # the most a word of the games may take in SEE
SEE_LONGER = {}                                     # name: reason - words that are allowed more


class Rows(Session):
    """The five sources of ../examples typed in, in three groups that must
    each fit into the flash together (all five do not), then SEE over
    every colon word of them: a word is meant to be read on the screen and
    typed in again, so none may take more than SEE_ROWS rows of the 31
    columns."""
    GROUPS = [["gamekit.fth", "blocks.fth", "trails.fth"], ["gamekit.fth", "paddle.fth"],
              ["gamekit.fth", "cave.fth"]]
    FILES = ["gamekit.fth", "blocks.fth", "trails.fth", "paddle.fth", "cave.fth"]

    def __init__(self, build):
        Session.__init__(self, build, "rows")
        b = build
        self.typed, self.flash = [], {}
        for g, group in enumerate(self.GROUPS):
            load = None
            for k, name in enumerate(group):
                run = "rows%d-%s" % (g, name.split(".")[0])
                t = Typed(b, run, name, load=load)
                # the user's characters: what the files so far have made
                # of them (blocks.fth and trails.fth share two)
                t.final.append(expect_glyphs(*[n.split(".")[0] for n in group[1:k + 1]]))
                if k > 1:
                    t.final.append(expect_erases(0))        # (see Blocks)
                self.typed.append((g, name, t))
                load = os.path.join(b.out, run + ".flash")
                self.flash[name] = load
            for name in group:
                self.flash[name] = load

    def take(self, x, what):
        self.failures += ["(%s) %s" % (what, f) for f in x.failures]
        self.checks += x.checks
        self.now += x.now
        self.result = x.result
        return not x.failures

    def run(self, extra_args=()):
        b = self.b
        sizes, last = [[] for g in self.GROUPS], -1
        for g, name, t in self.typed:
            if g != last:
                dp, fcp, last = b.syms["DPP"], b.ftop, g
            t.run()
            if not self.take(t, "typing " + name):
                return self
            sizes[g].append("%s %d + %d" % (name.split(".")[0], t.result_fcp - fcp, t.data - dp))
            dp, fcp = t.data, t.result_fcp
            if name == self.GROUPS[g][-1]:
                sizes[g] = "%s; in all %d + %d, %d and %d free" % (
                    ", ".join(sizes[g]), fcp - b.ftop, dp - b.syms["DPP"],
                    0x4000 - 8 - fcp, b.syms["VTOP"] - b.syms["PAD_GAP"] - dp)
        words = [(name, w) for name in self.FILES for w in colon_words(name)]
        if len(set(w for name, w in words)) != len(words):
            self.failures.append("a name is used twice in the five files")
            return self
        seen = {}

        def listed(name, w):
            def fn(v, rows):
                text = [r.rstrip() for r in rows]
                first = [k for k, r in enumerate(text) if r]
                if not first or not (text[first[0]] + " ").startswith(": %s " % w):
                    return "SEE %s does not begin with the name" % w
                last = [k for k, r in enumerate(text) if ";" in r]      # (no string of the games has a ;)
                if not last or not squeeze("".join(text)).endswith(";ok"):
                    return "SEE %s does not end with ; and ok" % w
                n = last[-1] - first[0] + 1
                seen[w] = n
                if n > SEE_ROWS and w not in SEE_LONGER:
                    return "SEE %s takes %d rows, more than %d" % (w, n, SEE_ROWS)
            return fn
        for name in self.FILES:
            gone = THROWN.get(name, [])
            ws = [w for w in colon_words(name) if w not in gone]
            for k in range(0, len(ws), 30):
                s = Session(b, "rows-see-%s%d" % (name.split(".")[0], k // 30), load=self.flash[name])
                for w in ws[k:k + 30]:
                    s.t("page see " + w.lower(), None, extra=250, check=listed(name, w))
                s.run()
                if not self.take(s, "SEE"):
                    return self
            if gone:
                # the words that the file throws away again: they are not
                # there; typed in once more, SEE lists them like the others
                s = Session(b, "rows-see-%s-gone" % name.split(".")[0], load=self.flash[name])
                for w in gone:
                    s.t("' " + w.lower(), w.lower() + "?")
                inside = False
                for line in fth_lines(name)[0]:
                    if line.startswith(": ") and line.split()[1] in gone:
                        inside = True
                    if inside:
                        inside = line.split()[-1] != ";"
                        s.t(line, "" if inside else "ok", blind=inside)
                for w in gone:
                    s.t("page see " + w.lower(), None, extra=250, check=listed(name, w))
                s.final.append(lambda res: None if not res.prog16 and not res.erases
                               else "defining %s again wrote to the flash" % " and ".join(gone))
                s.run()
                if not self.take(s, "SEE"):
                    return self
        for name in self.FILES:
            ws = colon_words(name)
            top = max(seen[w] for w in ws)
            self.info.append("%s: %d colon words; in SEE %d of them take 1 row, %d 2, %d 3%s; the longest: %s"
                             % (name, len(ws), sum(seen[w] == 1 for w in ws), sum(seen[w] == 2 for w in ws),
                                sum(seen[w] == 3 for w in ws),
                                "" if top <= 3 else ", %d more" % sum(seen[w] > 3 for w in ws),
                                ", ".join("%s %d" % (w, seen[w]) for w in ws if seen[w] == top)))
        for text in sizes:
            self.info.append("saved together, bytes of flash + variable space: " + text)
        return self


def sc_rows(b, nostall=False):
    return Rows(b) if b.cols == 31 else []


LIST_WORDS = [                                      # typed, and as LIST shows it
    ("marker m0", "MARKER m0"),
    ("variable v1 5 v1 !", "VARIABLE v1 \\ 5"),
    ("create buf 12 allot 7 buf !", "CREATE buf 12 ALLOT \\ 7"),
    ("77 constant k1", "77 CONSTANT k1"),
    ("icreate tb -31 h, 7 h, 1 h,", "ICREATE tb 65505 H, 7 H, 1 H,"),
    ("code inc $0405 h, end-code", "CODE inc 1029 H, END-CODE"),
    ("code bits $85a2 h, $4401 h, $c591 h, $0015f613 , $9432 h, $8185 h, $bfdd h, end-code",
     "CODE bits 34210 H, 17409 H, 50577 H, 62995 H, 21 H, 37938 H, 33157 H, 49117 H, END-CODE"),
    (": sq dup * ;", ": sq DUP * ;"),
    (": t1 5 0 do i sq . loop ;", ": t1 5 0 DO I sq . LOOP ;"),
]


def listed(want, last="ok", values=True):
    """Check for a screen that was cleared before LIST: it shows the texts
    of want, each beginning on a new row, and then last.  values=False:
    whatever the value is that follows a backslash."""
    def strip(words):
        if values:
            return words
        return [w for k, w in enumerate(words) if k == 0 or words[k - 1] != "\\"]

    def fn(v, rows):
        got = [r.split() for r in rows if r.strip()]
        have = strip([w for r in got for w in r])
        need = strip([w for t in want for w in t.split()]) + last.split()
        if have != need:
            return "LIST prints %r, expected %r" % (" ".join(have), " ".join(need))
        for t in want:
            if not any(r[:2] == t.split()[:2] for r in got):
                return "LIST: %r does not begin on a new row" % t
    return fn


def sc_list(b, nostall=False):
    """LIST: the words in RAM, the oldest first, each as SEE prints it and
    on a row of its own; with a name: from that word on, saved or not;
    what it prints can be typed in again and lists as the same; a long
    listing stops when the screen is full, Esc ends it."""
    s = Session(b, "list", nostall)
    # (on the narrow screen all of them are more than a screen: without bits)
    words = [w for w in LIST_WORDS if b.cols >= 31 or " bits " not in w[0]]
    bits, eight = ("255 bits . ", "8 ") if b.cols >= 31 else ("", "")
    shown = [w for _, w in words]
    s.t("list", "ok")                               # nothing there
    for src, _ in words:
        s.t(src) if len(src) < LINE_MAX else (s.t(src[:src.index(" , ") + 2]), s.t(src[src.index(" , ") + 3:]))
    s.t("page list", None, extra=900, check=listed(shown))
    s.t("page list k1", None, extra=700, check=listed(shown[3:]))
    s.t("save", "ok", extra=700)
    s.t("page list", None, extra=100, check=listed([]))
    s.t(": t2 t1 5 inc . ;")
    s.t("page list", None, extra=300, check=listed([": t2 t1 5 inc . ;"]))
    s.t("page list tb", None, extra=900, check=listed(shown[4:] + [": t2 t1 5 inc . ;"]))
    s.t("page " + bits + "t2", eight + "0 1 4 9 16 6 ok", shown="")
    s.t("list nosuch", "nosuch?")
    # what LIST printed, typed in: the same words again
    s.t("m0", "ok", extra=700)
    s.page()
    for w in shown:
        for line in see_lines(w, 60):
            s.t(line, None)
    s.t("page list", None, extra=900, check=listed(shown, values=False))      # (the values were comments)
    s.t("page " + bits + "t1 k1 . tb h@signed .", eight + "0 1 4 9 16 77 -31 ok", shown="")
    # a listing longer than the screen: of the kernel's words, each a row
    full = lambda v, rows: None if all(r.strip() == "kernel" for r in rows[1:b.rows - 1]) and \
        rows[b.rows - 1].rstrip() == MORE else "the listing did not stop at the end of the screen, with an arrow"
    s.t("page list dup", None, extra=300, check=full)
    s.keys("x")
    s.look("a key", full, wait=300)
    s.keys("\\e")
    s.now += 60
    s.t("page 1 2 + .", "3 ok", shown="")
    s.final.append(flash_clean)
    return s


def sc_change(b, nostall=False):
    """The call table: ": NAME ... ;" for a colon word of the user replaces
    it for all its callers, in RAM and in flash, compiled before or after;
    EMPTY and a marker bring back what was there, SAVE keeps the change
    over a power cycle; inside its own definition the name is the version
    before, RECURSE the new one; words of the kernel and words that are
    not colon words are hidden as ever, not replaced."""
    s = Session(b, "change", nostall)
    sy = b.syms

    def table(n):
        """n slots in use, and the dictionary below them."""
        def fn(v, rows):
            if v["SLOT"] != sy["RMAP"] - 2 * n - 2:
                return "%d slots in use, expected %d" % ((sy["RMAP"] - v["SLOT"]) // 2 - 1, n)
            if v["CP"] > v["SLOT"]:
                return "the dictionary is in the call table"
        return fn

    s.t(": step 1 . ; : run step step ; run", "1 1 ok", check=table(2))
    s.t(": step 2 . ; run", "change step 2 2 ok", check=table(2))           # a caller in RAM
    s.t("save run", "2 2 ok", extra=400)
    s.t(": step 3 . ; run", "change step 3 3 ok")                           # a caller in flash
    s.t(": step 4 . ; : step 5 . ; : step 6 . ; run", "change step change step change step 6 6 ok")
    s.t(": twice step step ; twice ' step execute", "6 6 6 ok", check=table(3))   # compiled afterwards
    s.t("empty run", "2 2 ok", check=table(2))                              # what was saved
    s.t("twice", "twice?")
    s.t(": step 7 . ; save run", "change step 7 7 ok", extra=400)
    s.reset()
    s.t("run", "7 7 ok", check=table(2))
    # its own name in a definition: the version before
    s.t(": step step 8 . ; run", "change step 7 8 7 8 ok")
    s.t(": step step 9 . ; run", "change step 7 8 9 7 8 9 ok")
    s.t("save", "ok", extra=400)
    s.reset()
    s.t("run", "7 8 9 7 8 9 ok", check=table(2))
    s.page()
    # RECURSE: the new one
    s.t(": cnt ?dup if dup . 1- recurse then ; 3 cnt", "3 2 1 ok")
    s.t(": cnt ?dup if dup 2* . 1- recurse then ; 3 cnt", "change cnt 6 4 2 ok", check=table(3))
    # a marker takes the change away again, saved or not
    s.t("empty marker m1")
    s.t(": step 0 . ; run", "change step 0 0 ok")
    s.t("save run", "0 0 ok", extra=400)
    s.t(": step 1 . ; run", "change step 1 1 ok")
    s.t("m1", "ok", extra=700)
    s.t("run", "7 8 9 7 8 9 ok", check=table(2))
    s.page()
    # a word of the kernel is not replaced: the new one hides it, for
    # what is compiled from now on
    s.t(": negate 7 ;", "reDef negate ok")
    s.t("1 negate . -5 abs .", "7 5 ok")
    # nor is a word that is not a colon word, and a colon word is not
    # replaced by one of another kind
    s.t("variable step", "reDef step ok")
    s.t("3 step ! run step @ .", "7 8 9 7 8 9 3 ok")
    s.t(": step 1 . ; run step", "reDef step 7 8 9 7 8 9 1 ok")
    s.t("5 constant run", "reDef run ok")
    s.t("run .", "5 ok")
    s.t("empty run", "7 8 9 7 8 9 ok", check=table(2))
    s.page()
    # an error in the new definition: the old one stays
    s.t(": step 1 nosuch ;", "change step nosuch? ok")
    s.t("run", "7 8 9 7 8 9 ok", check=table(2))
    # LIST and SEE show a word that was replaced once, where it was first,
    # as it is now; a call of the version before by its address
    s.t("marker m2 : a1 1 ; : b1 a1 2 ; : a1 3 ;", "change a1 ok")
    s.t("page list", None, extra=300, check=listed(["MARKER m2", ": a1 3 ;", ": b1 a1 2 ;"]))
    s.t("save", "ok", extra=400)
    s.t(": a1 4 ; : c1 b1 ;", "change a1 ok")
    s.t("page list", None, extra=300, check=listed([": a1 4 ;", ": c1 b1 ;"]))
    s.t("page list m2", None, extra=300, check=listed(["MARKER m2", ": a1 4 ;", ": b1 a1 2 ;", ": c1 b1 ;"]))
    s.t("page see b1 see a1", ": b1 a1 2 ; : a1 4 ; ok", shown="", extra=200)
    s.t("c1 . .", "2 4 ok")
    s.t("m2", "ok", extra=700)
    s.page()
    # the turnkey word in a new version
    s.t(": app .\" APP-ONE\" cr ; save ' app app!", "ok", extra=400)
    s.t(": app .\" APP-TWO\" cr ; save", "change app ok", extra=400)
    s.reset(boot=1500)
    s.look("turnkey after reset", lambda v, rows: None
           if rows[0].startswith("APP-TWO") and not any("APP-ONE" in r for r in rows)
           else "the turnkey word did not run in its new version")
    s.t("run", "7 8 9 7 8 9 ok", check=table(3))
    s.final.append(flash_clean)
    return s


def sc_change_game(b, nostall=False):
    """A saved game, changed the way a line of BASIC is: SEE a word of
    examples/paddle.fth, type it in again with other numbers, play.  The
    word is SERVE: as it comes it puts the ball in a random point row,
    6..30; the new one always serves from row 4, where the old one never
    does.
    EMPTY brings the old game back, SAVE keeps the new one; NOPADDLE takes
    all of it away."""
    if b.cols != 31:
        return []                                   # the games are laid out for 31 columns
    g = Game(b, "change-game", "paddle.fth")
    s = g.play
    s.pins = False
    old = ": SERVE 30 BX ! 13 RND 2* 6 + BY ! 2 RND 2* 1- DY ! 30 T ! ;"
    new = ": SERVE 30 BX ! 4 BY ! 1 DY ! 30 T ! ;"

    def served(changed):
        def fn(v, rows):
            ball, st = paddle_ball(rows), paddle_vars(b, v)
            if changed and (ball != [(30, 4)] or st["dy"] != 1):
                return "ball at %s going %d, expected in point row 4, going down" % (ball, st["dy"])
            if not changed and (len(ball) != 1 or ball[0][0] != 30 or not 6 <= ball[0][1] <= 30
                                or st["dy"] not in (-1, 1)):
                return "ball at %s going %d, expected in one of the point rows 6..30, going up or down" % (
                    ball, st["dy"])
        return fn

    def play(changed, what):
        s.keys("paddle\\r")
        s.now += 500
        s.look("PADDLE " + what, served(changed))
        s.keys("\\e")
        s.now += 300
        s.page()

    s.t("list", "ok")                               # all of it is in flash
    s.t("see serve", old + " ok", extra=100)
    play(False, "as it was typed")
    s.t(new, "change SERVE ok")
    s.t("page list", None, extra=200, check=listed([new]))
    s.t("page see start", ": START G 24 0 FILL 17 0 POS ! 17 1 POS ! COURT 1 DX ! SERVE .SC BALL ; ok", shown="", extra=200)
    play(True, "with the new SERVE")
    s.t("empty")
    play(False, "after EMPTY")
    s.t(new, "change SERVE ok")
    s.t("save", "ok", extra=400)
    s.reset()
    s.t("list", "ok")
    play(True, "saved, after a power cycle")
    s.t("see serve", new + " ok", extra=100)
    s.t("nopaddle", "ok", extra=1500)
    s.t("serve", "serve?")
    s.t("' top drop 3 .", "3 ok")                   # gamekit is still there
    s.final.append(flash_clean)
    return g


def sc_change_full(b, nostall=False):
    """The call table and the dictionary meet: RAM full, and nothing is
    damaged; with words in flash too, whose slots take room for good."""
    s = Session(b, "change-full", nostall)
    sy = b.syms
    seen = {"n": 0}

    def fill(first):
        """Empty colon words (12 bytes and a slot each) until one does not
        fit; the number of the last one that was tried."""
        n = first
        while n < first + 80:
            line = " ".join(": a%02d ;" % k for k in range(n, n + 5))
            if (n - first) % 20 == 0:
                s.page()
            s.t(line, None)
            n += 5
            room = sy["RMAP"] - sy["RDICT"] - 2 * n - 2 - 12 * (n - first)
            if room < 14:
                break
        return n

    def whole(v, rows):
        if v["CP"] > v["SLOT"]:
            return "the dictionary is in the call table"
        if v["LAST"] != v["CONTEXT"]:
            return "an unfinished word was left"

    n = fill(0)
    s.page()
    s.t("7 a00 a%02d . depth ." % (n - 10), "7 0 ok", check=whole)
    s.t("a%02d" % (n - 1), "a%02d?" % (n - 1), check=lambda v, rows: None
        if 0 <= v["SLOT"] - v["CP"] < 14 else "RAM full with %d bytes left" % (v["SLOT"] - v["CP"]))
    s.t(": a00 77 ;", "change a00 RAM full ok", check=whole)    # no room for a new version either
    s.t("a00 depth .", "0 ok")
    s.t("empty : a00 5 ; a00 .", "5 ok", check=lambda v, rows: None
        if v["SLOT"] == sy["RMAP"] - 4 else "EMPTY did not free the slots")
    s.t("empty")
    # 30 words in flash: their slots stay
    for k in range(0, 30, 5):
        s.t(" ".join(": b%02d %d ;" % (j, j) for j in range(k, k + 5)))
    s.t("save", "ok", extra=900, check=lambda v, rows: None
        if v["SLOT"] == sy["RMAP"] - 62 else "30 saved words: the table is not 30 slots")
    n = fill(30)
    s.page()
    s.t("b00 . b29 . a30 a%02d depth ." % (n - 10), "0 29 0 ok", check=whole)
    s.t("a%02d" % (n - 1), "a%02d?" % (n - 1), check=lambda v, rows: None
        if 0 <= v["SLOT"] - v["CP"] < 14 else "RAM full with %d bytes left" % (v["SLOT"] - v["CP"]))
    s.t(": b29 99 ;", "change b29 RAM full ok", check=whole)
    s.t("b29 . empty b29 . : b29 99 ; b29 .", "29 29 change b29 99 ok", check=whole)
    s.final.append(flash_clean)
    return s


def sc_stacks(b, nostall=False):
    """The heaviest things a user does at the prompt, for the stack marks
    (the games are measured in their own runs): a full data stack shown
    with .S in binary, a recursion of 16 levels that waits at the bottom
    while a tone plays (two interrupts on top of each other), and SAVE,
    a marker and its removal."""
    out = []
    s = Session(b, "stack-dot")
    s.t("1 2 3 4 5 6 7 8 9 10 11 12 .s", "1 2 3 4 5 6 7 8 9 10 11 12 <sp ok")
    s.t("2drop 2drop 2drop 2drop 2drop page 2 base ! .s decimal", "1 10 <sp ok", shown="")
    s.t("page -1 2 base ! . decimal .s", "1" * 32 + " 1 2 <sp ok", shown="")
    out.append(s)
    s = Session(b, "stack-deep")
    s.t(": dz dup if 1- recurse else drop 3000 begin 1- dup", "", blind=True)
    s.t("0 = until drop then ;")
    s.t("page 11 22 33 3000 900 beep 15 dz . . .", "33 22 11 ok", extra=250, shown="")
    s.now += 900
    out.append(s)
    s = Session(b, "stack-save")
    s.t("marker m1")
    s.t(": a1 1 2 3 ; : a2 a1 a1 + + ; variable v1 save", extra=700)
    s.t("page a2 + + + . see a2", "12 : a2 a1 a1 + + ; ok", extra=300, shown="")
    s.t("page m1", extra=700, shown="")
    s.final.append(flash_clean)
    out.append(s)
    return out


def sc_arrows(b, nostall=False):
    """The cursor keys: their key codes, and what EMIT and the input line
    make of them."""
    s = Session(b, "arrows")
    s.t(": k4 4 0 do key . loop ;")
    s.keys("k4\\r")
    s.now += 80
    s.press("^<_>")
    s.now += 150
    s.look("KEY with the four cursor keys", lambda v, rows: None if squeeze("".join(rows)).endswith(
        "k4201202203204ok") else "the key codes should be 201 202 203 204 (up, left, down, right)")
    s.t(": q begin ?key until . ;")
    s.keys("q\\r")
    s.now += 80
    s.press(">")
    s.now += 100
    s.look("?KEY with cursor right", lambda v, rows: None if squeeze("".join(rows)).endswith("q204ok")
           else "?KEY should have given 204")
    s.t("201 $7f and emit 204 $5f and emit", "IL ok")
    s.t("'x' emit 201 emit 204 emit 'y' emit", "xy ok")                 # EMIT shows nothing for them
    s.keys("12")                                    # the input line takes neither them nor Tab
    s.press("^<_>")
    s.keys("\\t3 .\\r")
    s.now += 200
    s.look("cursor keys and Tab in a line", lambda v, rows: None if squeeze("".join(rows)).endswith(
        "emitxyok123.123ok") else "the line should read 123 . and give 123")
    return s


SCENARIOS = [
    # name, function, run with both flash models, part of --quick
    ("basic", sc_basic, False, True),
    ("ram", sc_ram, False, False),
    ("save", sc_save, True, True),
    ("errors", sc_errors, True, False),
    ("video", sc_video, False, False),
    ("turnkey", sc_turnkey, True, False),
    ("marker", sc_marker, True, False),
    ("title", sc_title, True, True),
    ("cut", sc_cut, True, True),
    ("words", sc_words, False, False),
    ("see", sc_see, False, True),
    ("scratch", sc_scratch, False, True),
    ("names", sc_names, False, True),
    ("byaddr", sc_byaddr, False, True),
    ("kit", sc_kit, False, True),
    ("code", sc_code, False, True),
    ("recurse", sc_recurse, False, True),
    ("gfx", sc_gfx, False, True),
    ("glyph", sc_glyph, True, True),
    ("beep", sc_beep, False, True),
    ("list", sc_list, False, True),
    ("cut-ops", sc_cut_ops, True, True),
    ("change", sc_change, True, True),
    ("change-full", sc_change_full, False, False),
    ("change-game", sc_change_game, False, False),
    ("arrows", sc_arrows, False, True),
    ("stacks", sc_stacks, False, True),
    ("paddle", sc_paddle, False, False),
    ("blocks", sc_blocks, False, False),
    ("trails", sc_trails, False, False),
    ("cave", sc_cave, False, False),
    ("rows", sc_rows, False, False),
    ("bench", sc_bench, False, False),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("build")
    ap.add_argument("--emu", default="../../emu/ch32emu")
    ap.add_argument("--nm", default="riscv64-linux-gnu-nm")
    ap.add_argument("--stock", default="")
    ap.add_argument("--only", default="")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--jobs", type=int, default=min(16, os.cpu_count() or 1))
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    if not os.path.exists(a.emu):
        print("forthtest: simulator %s not found" % a.emu)
        return 2
    b = Build(a.build, a.emu, a.nm, a.stock, a.v)
    only = [x for x in a.only.split(",") if x]
    unknown = [x for x in only if x not in [sc[0] for sc in SCENARIOS]]
    if unknown:
        print("forthtest: no such scenario: %s (there are: %s)" % (
            ", ".join(unknown), ", ".join(sc[0] for sc in SCENARIOS)))
        return 2
    sessions = []
    for name, fn, both, quick in SCENARIOS:
        if only and name not in only:
            continue
        if a.quick and not quick:
            continue
        for ns in ((False, True) if both else (False,)):
            r = fn(b, nostall=ns, quick=True) if name == "cut" and a.quick else fn(b, nostall=ns)
            sessions += r if isinstance(r, list) else [r]
    print("== RVPC eForth in the simulator: %s (%dx%d), %d runs ==" % (
        a.build, b.cols, b.rows, len(sessions)))
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as ex:
        stock = ex.submit(bench_stock, b) if any(s.name == "bench" for s in sessions) else None
        futs = [ex.submit(s.run) for s in sessions]
        for f in futs:
            f.result()
    rc = 0
    cuts = {}
    for s in sessions:
        r = s.result
        if re.match(r"cut\d", s.name) and not s.failures:
            k = "cut" + ("-nostall" if s.nostall else "")
            c = cuts.setdefault(k, [0, 0, 0])
            c[0] += 1
            c[1] += r.erases
            c[2] += 1 if r.erases == 0 else 0
            continue
        note = "%d lines, %.1f s simulated, %s flash writes, %s page erases" % (
            len(s.checks), s.now / 1000, r.prog16, r.erases)
        if s.failures:
            rc = 1
            print("FAIL  %-16s %s" % (s.name, note))
            for f in s.failures[:None if a.v else 6]:
                print("      " + f)
            if len(s.failures) > 6 and not a.v:
                print("      ... and %d more (see %s/%s.log)" % (len(s.failures) - 6, b.out, s.name))
        else:
            print("PASS  %-16s %s" % (s.name, note))
            for line in s.info:
                print("      " + line)
        if s.name == "bench" and not s.failures:
            o = s.out
            st = stock.result() if stock else None
            print("      benchmark: 100000 x FOR NEXT, empty / with 8 primitives in the loop; "
                  "simulated ms")
            print("        %-34s %6s %6s   per primitive" % ("", "empty", "8 prim"))
            rows = [("this kernel, word in RAM, FAST", "ram-fast"),
                    ("this kernel, word in flash, FAST", "flash-fast"),
                    ("this kernel, word in RAM, screen on", "ram-slow"),
                    ("this kernel, word in flash, screen on", "flash-slow")]
            if st:
                o["stock"] = st
                rows.insert(0, ("stock RV003eForth (flash, no video)", "stock"))
            for label, key in rows:
                e, p = o[key]
                print("        %-34s %6d %6d   %5.1f cycles" % (label, e, p, (p - e) * 48000 / 800000))
            if st:
                d = ((o["flash-fast"][1] - o["flash-fast"][0]) - (st[1] - st[0])) * 48000 / 800000
                print("        NEXT in flash costs %.1f cycles more per primitive than in the stock "
                      "kernel (simulator's cycle model)" % d)
    for k, c in sorted(cuts.items()):
        print("PASS  %-16s %d runs, SAVE cut at different moments: %d times it was already "
              "complete, else 1..5 page erases to clean up (%d in all)" % (k, c[0], c[2], c[1]))
    marks = [m for m in STACK_MARKS if not m[3]]
    if marks:
        d = min(marks, key=lambda m: m[1])
        r = min(marks, key=lambda m: m[2])
        dsz, rsz = b.syms["SPP"] - b.syms["VTOP"], b.syms["RAM_end"] - b.syms["SPP"]
        ok = d[1] >= STACK_MIN[0] and r[2] >= STACK_MIN[1]
        print("%s  %-16s %d runs: data stack, most used %d of %d bytes (%s), %d never used; "
              "return stack, most used %d of %d bytes (%s), %d never used%s" % (
                  "PASS" if ok else "FAIL", "stack marks", len(marks), dsz - d[1], dsz, d[0], d[1],
                  rsz - r[2], rsz, r[0], r[2],
                  "" if ok else "; at least %d and %d bytes must stay unused" % STACK_MIN))
        if a.v:
            for m in sorted(marks, key=lambda m: m[1] + m[2])[:12]:
                print("      %-18s data stack %3d used, return stack %3d used" % (m[0], dsz - m[1], rsz - m[2]))
        if not ok:
            rc = 1
    print("== %s ==" % ("all passed" if rc == 0 else "FAILED"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
