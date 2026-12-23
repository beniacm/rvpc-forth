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
#                 marker cut words see bench); --quick: basic, save, see and
#                 one cut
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
# page erases.
#
# The scenarios marked "both" run twice, with the simulator's two models of
# a busy flash controller (CPU stalled / flash still readable).

import argparse
import concurrent.futures
import os
import re
import subprocess
import sys
import zlib

KEY_MS = 10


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
        self.d0 = s["DRV_VARS"] & ~15           # dumps: driver variables, screen,
        self.d1 = s["RMAP"]                     # the Forth's user area, TIB, RAM dictionary


class Session:
    """One simulator run: lines to type, times, expectations."""

    def __init__(self, build, name, nostall=False, strict=True):
        self.b = build
        self.name = name + ("-nostall" if nostall else "")
        self.nostall = nostall
        self.strict = strict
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

    # ---------------------------------------------------------------- script
    def allowance(self, line):
        n = len(line.split())
        return (20 + 5 * n) if self.fast else (45 + 24 * n)

    def keys(self, text, at=None):
        """Type without Enter and without a check (text may hold \\e, \\b ...)."""
        t = self.now if at is None else at
        self.args += ["--keys", "@%.1f:%s" % (t, text)]
        n = len(text.replace("\\\\", "\\").replace("\\e", "e").replace("\\b", "b").replace("\\r", "r"))
        self.now = max(self.now, t + n * KEY_MS)

    def dump(self):
        self.dumps.append("0x%X:%d@%.1f" % (self.b.d0, self.b.d1 - self.b.d0, self.now))
        self.ndumps += 1
        return self.ndumps - 1

    def t(self, line, out="ok", extra=0, shown=None, check=None, exact=True):
        """Type a line and Enter.  The screen must end with the line as it
        shows (shown, default: as typed) followed by out.  check(vars, rows)
        may examine the dump as well and return an error text."""
        self.keys(line.replace("\\", "\\\\") + "\\r")
        self.now += self.allowance(line) + extra
        want = None
        if out is not None:
            want = squeeze((line if shown is None else shown) + out)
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

    # ------------------------------------------------------------------- run
    def run(self, extra_args=()):
        b = self.b
        flash = os.path.join(b.out, self.name + ".flash")
        # The simulator takes 32 dump requests per run.  A scenario with
        # more is simply run again, from the start, for the next 32 (the
        # simulation is deterministic).
        dumps, part = [], 0
        while True:
            cmd = [b.emu, b.elf, "--ms", "%.0f" % (self.now + 20), "--key-ms", str(KEY_MS),
                   "--stats", "--save-flash", flash] + self.args + list(extra_args)
            for d in self.dumps[32 * part:32 * part + 32]:
                cmd += ["--dump", d]
            if self.strict:
                cmd.append("--strict")
            if self.nostall:
                cmd.append("--flash-nostall")
            p = subprocess.run(cmd, capture_output=True)
            text = p.stderr.decode("latin-1")
            with open(os.path.join(b.out, self.name + ".log"), "w" if part == 0 else "a") as f:
                f.write(" ".join(cmd) + "\n" + text)
            if p.returncode != 0:
                tail = [l for l in text.splitlines() if l.startswith("ch32emu:")][-3:]
                self.failures.append("simulator exit status %d: %s" % (p.returncode, " / ".join(tail)))
            dumps += self.parse_dumps(text)
            part += 1
            if 32 * part >= len(self.dumps) or p.returncode != 0:
                break
        self.runs = part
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
        res = Result(text, flash, b)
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
        for name in ("BOOT", "BASE", "CONTEXT", "CP", "DP", "LAST", "FCP", "FLAST", "FDP"):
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
        p, out = s["CTOP"], []
        while True:
            n = self.h(p)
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
            n = self.flash[na] & 0x3F
            names.append(self.flash[na + 1:na + 1 + n].decode("latin-1"))
            link = self.h(na - 2)
            if link >= na:
                raise Failed("link field at 0x%04x does not point down (0x%04x)" % (na - 2, link))
            na = link
        return names

    def blank_from(self, a):
        return all(b == 0xFF for b in self.flash[a:])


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
    except Failed as e:
        return str(e)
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
    full = "1 drop " * 11 + "9 ."                           # 80 characters: the buffer is full,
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


def use_set(s, v=True, sq=9):
    s.page()
    s.t("3 sq . 3 cube . -5 sgn . 0 sgn . 7 sgn .", "%d 27 -1 0 1 ok" % sq)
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
    s.t(": sq dup + ;", "reDef sq ok")                      # redefinition
    s.t("3 sq . 3 cube .", "6 27 ok")                       # cube keeps the old one
    s.t(": two 2 0 do 3 0 do j . i . loop loop ; two", "0 0 0 1 0 2 1 0 1 1 1 2 ok")
    s.t(": q 0 0 ?do 9 . loop 9 6 do i . 3 = if leave then loop ; 3 q", "6 ok")
    s.t(": dn 0 10 do i . -4 +loop ; dn", "10 6 2 ok")
    s.page()
    s.t(": aft1 3 for aft i . then next ; aft1", "2 1 0 ok")
    s.t(": x1 1 nosuch 2 ;", "nosuch?")                      # an error inside a definition:
    s.t("x1", "x1?")                                        # ... the definition is gone
    s.t(": bad then ;", "structure")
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
    s.t(": sq 1+ ; : mix 4 sq 4 cube + ;", "reDef sq ok")
    s.t("mix . save mix .", "69 69 ok", extra=250)
    s.reset()
    use_set(s, v=False, sq=4)
    s.t("2 p4 . hi3 mix . 4 sq .", "16 Hello!Hello! 69 5 ok")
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
    # a colon definition that does not fit any more is taken back
    s.t(": w2 " + body + ";", "RAM full")
    s.t("w2", "w2?", check=lambda v, rows: None if v["CP"] == seen["cp"] and v["LAST"] == v["CONTEXT"]
        else "the unfinished word was not taken out")
    s.t("w1 . big h@ .", "14 65535 ok")
    s.page()
    s.t("icreate big2 f1", "RAM full")                       # runs out while a RAM word runs
    s.t(": w3 ;", "RAM full")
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
    s.t(": f1 %d for -1 , next ;" % ((sy["RDICT_SIZE"] - 12) // 4 - 1))
    s.t("save", "ok", extra=60)
    block = 8 + sy["RDICT_SIZE"]                            # a block that fills the RAM dictionary
    room = sy["Flash_end"] - sy["CTOP"] - 8 - 28             # after f1's block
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
        if v["BOOT"] == v["FLAST"] + 4 else "'BOOT is not the word app")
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
           if "eForth" in rows[1] and v["FCP"] == sy["CTOP"] and v["LAST"] == sy["KLAST"]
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
    s.t("a2 . m1 a2", "42 a2?", check=lambda v, rows: None          # a pending marker = EMPTY
        if (v["FCP"], v["DP"], v["CP"]) == (seen["fcp"], seen["dp"], sy["RDICT"]) else "pending marker")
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
        if (v["FCP"], v["DP"], v["CP"]) == (seen["fcp"], seen["dp"], sy["RDICT"])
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
        s.t(": keep 11 ; save", "ok", extra=100, check=lambda v, rows, seen=seen: seen.update(fcp=v["FCP"]))
        s.t(": l1 " + body + ";")
        s.t(": l2 " + body + ";")
        s.keys("save\\r")
        s.reset(at=s.now + cut, boot=700)

        def after(v, rows, seen=seen):
            seen["done"] = v["FCP"] != seen["fcp"]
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
        s.final.append(lambda r, seen=seen: None if seen.get("done") or 1 <= r.erases <= 5 else
                       "%s page erases to clean up after the cut SAVE (expected 1..5)" % r.erases)
        s.final.append(lambda r, seen=seen: None if not seen.get("done") or r.erases == 0 else
                       "%s page erases although the SAVE was complete" % r.erases)
        out.append(s)
    return out


def sc_words(b, nostall=False):
    """WORDS and DUMP on the narrow screen."""
    s = Session(b, "words")
    n = b.syms["DUMP_COLS"]

    def full(v, rows):
        if not all(r.startswith(" ") and r.strip() and r[-1] == " " for r in rows[1:b.rows - 1]):
            return "WORDS: a name was split at the margin, or the page is not full"
        if rows[0].strip() != "words" or rows[b.rows - 1].strip() or v["row"] != b.rows - 1:
            return "WORDS did not stop when the screen was full"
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
    s.look("WORDS, second page", lambda v, rows: None if v["row"] == b.rows - 1 and
           not rows[b.rows - 1].strip() and "zz" not in rows[1] else "no second page", wait=300)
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
            n = self.byte(na) & 0x3F
            name = self.data[na + 1 - self.base:na + 1 + n - self.base].decode("latin-1")
            ca = (na + 1 + n + 1) & ~1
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
        for where in ("RAM", "flash"):
            for name, src, want in self.group:
                s.page()
                s.t("see " + name, None, extra=12 * len(want.split()),
                    check=self.seen(where, name, want))
            if where == "RAM":
                s.t("save", "ok", extra=4 * sum(len(src) for _, src, _ in self.group))

    def seen(self, where, name, want):
        def fn(v, rows):
            got = see_text(rows)
            self.text[(where, name)] = got
            if got != want:
                return "SEE of %s in %s prints %r, expected %r" % (name, where, got, want)
            if where == "flash" and got != self.text.get(("RAM", name)):
                return "SEE of %s prints another text from flash than from RAM" % name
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
    """SEE of data words, constants, code and kernel words; the marks;
    a listing longer than the screen."""
    s = Session(b, "see-misc")
    s.t("fast")
    s.t(SEE_SQ + " : t7 $fc02 $8123fc02 -1022 100000 0 ;")
    s.t("42 constant c1 variable v1 create a1 12 allot variable v2")
    s.t("7 v1 ! 5 a1 ! 9 v2 ! see c1", "42 CONSTANT c1 ok")
    s.t("see v1 see a1", "CREATE v1 4 ALLOT \\ 7 CREATE a1 12 ALLOT \\ 5 ok")
    s.t("see v2 save see a1", "CREATE v2 4 ALLOT \\ 9 CREATE a1 12 ALLOT \\ 5 ok", extra=250)
    s.t("create a1x 12 allot", "ok", check=lambda v, rows: None             # as SEE prints it
        if v["DP"] == v["FDP"] + 12 else "CREATE a1x 12 ALLOT: DP")
    s.t("42 CONSTANT c1x", "ok", check=lambda v, rows: None
        if RamDict(b, v).body("c1x") == [0x9282, ("word", 42), ("word", 0)] else "42 CONSTANT c1x")
    s.page()
    s.t("see here see ?", ": HERE DP @ ; : ? @ . ; ok")
    s.t("hex see t7 decimal", ": t7 FC02 8123FC02 FFFFFC02 186A0 0 ; ok", extra=100)
    s.t("see nosuch", "nosuch?")
    s.t("see dup", None, check=lambda v, rows: None
        if re.search(r"CODE DUP \\ %d +ok" % b.syms["DUP"], "".join(rows)) else "see dup")
    s.t("see >r", None, check=lambda v, rows: None
        if re.search(r"CODE >R \\ \d+ COMPILE-ONLY +ok", "".join(rows)) else "see >r")
    s.page()
    s.t("see spaces", None, extra=100, check=lambda v, rows: None           # hand made, in the kernel
        if re.fullmatch(r": SPACES 0 MAX >R \d+\? BEGIN SPACE THEN NEXT ;", see_text(rows))
        else "see spaces: " + see_text(rows))
    s.page()
    s.t("see then", None, extra=100, check=lambda v, rows: None
        if see_text(rows).endswith("; IMMEDIATE") else "see then: no IMMEDIATE")
    # a word that a newer one hides; ICREATE and MARKER words
    s.page()
    s.t(": cube dup sq * ; : sq dup + ; see cube", "reDef sq : cube DUP sq? * ; ok", extra=60,
        shown=": cube dup sq * ; : sq dup + ; see cube")
    s.t("empty marker m1 icreate tb 1 , see m1 see tb", ": m1 MARKER : tb ICREATE ok", extra=60)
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
        if v["row"] != b.rows - 1 or rows[b.rows - 1].strip() or rows[b.rows - 2].strip() != long:
            return "SEE did not stop when the screen was full"
    s.keys("see big\\r")
    s.look("SEE, screen full", stopped, wait=250)
    s.keys("x")
    s.look("SEE, the rest", lambda v, rows: None
           if squeeze("".join(rows)).endswith(long + ";ok") else "SEE did not go on after a key", wait=150)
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


SCENARIOS = [
    # name, function, run with both flash models, part of --quick
    ("basic", sc_basic, False, True),
    ("ram", sc_ram, False, False),
    ("save", sc_save, True, True),
    ("errors", sc_errors, True, False),
    ("video", sc_video, False, False),
    ("turnkey", sc_turnkey, True, False),
    ("marker", sc_marker, True, False),
    ("cut", sc_cut, True, True),
    ("words", sc_words, False, False),
    ("see", sc_see, False, True),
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
        if s.name.startswith("cut") and not s.failures:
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
    print("== %s ==" % ("all passed" if rc == 0 else "FAILED"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
