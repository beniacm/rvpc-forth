#!/usr/bin/env python3
# mkgames.py - make a flash image that has the example games saved in it
#
# Part of RVPC eForth.  GPL-3.0-only, see main.S.
#
# usage: python3 -I tools/mkgames.py BUILD_DIR [--games "NAME ..."]
#                     [--emu PATH] [--nm PROG]
#        --games  the games to put in, of paddle blocks trails cave, in
#                 this order (default: paddle; gamekit always comes first)
#        ("make games" calls it, "make games GAMES='blocks trails'"
#        for another choice; 31-column builds only)
#
# This Forth keeps no source text, so the image is made the way a user
# would make it: the simulator (emu/ch32emu) runs BUILD_DIR/forth.elf and
# types examples/gamekit.fth and the games' files on its PS/2 keyboard,
# each in a run of its own that starts from the flash the run before has
# left.  A last run types TITLE and the image's name: the games' names
# joined with "+", cut to 16 characters (PADDLE, BLOCKS+TRAILS, CAVE).  The
# flash of that run is written to BUILD_DIR/forth-16k-games.bin, after
# these checks:
#   - every line was taken (the checks of forthtest.py while typing);
#   - the kernel's part of the image is the same, byte for byte, as in
#     forth-16k.bin, and the flash behind the saved words is blank.  The
#     two pages of the user's characters (144..159) are not the kernel's:
#     they hold the shapes that the GLYPH! lines of the games' files
#     made, and nothing else (the shapes that tools/mkgfx.py draws, and
#     for cave.fth the pictures in forthtest.py);
#   - tools/imageid.py reads the name out of the image, and as its
#     version the number of blocks that were saved;
#   - a simulated board that starts from the image alone knows the words,
#     and each game draws its screen and ends with Esc.
# Exit status 0 = image written, 1 = a check failed (no image), 2 = could
# not run.

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import forthtest as ft

GAMES = ["paddle", "blocks", "trails", "cave"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("build")
    ap.add_argument("--games", default="paddle")
    ap.add_argument("--emu", default="../../emu/ch32emu")
    ap.add_argument("--nm", default="riscv64-linux-gnu-nm")
    a = ap.parse_args()
    if not os.path.exists(a.emu):
        print("mkgames: simulator %s not found" % a.emu)
        return 2
    games = a.games.split()
    if not games or [g for g in GAMES if g in games] != games:
        print("mkgames: --games takes names of %s, in this order" % " ".join(GAMES))
        return 2
    files = ["gamekit.fth"] + [g + ".fth" for g in games]
    b = ft.Build(a.build, a.emu, a.nm, "", True)
    if b.cols != 31:
        print("mkgames: the games are laid out for the 31-column builds")
        return 2
    out = os.path.join(a.build, "forth-16k-games.bin")
    if os.path.exists(out):
        os.remove(out)
    sy = b.syms

    def failed(s, what):
        if s.failures:
            print("mkgames: %s failed:" % what)
            for f in s.failures:
                print("    " + f)
        return bool(s.failures)

    # --- type the files in --------------------------------------------------
    load, dp = None, sy["DPP"]
    fcp0, sizes = b.ftop, []
    for name in files:
        run = "games-" + name.split(".")[0]
        t = ft.Typed(b, run, name, load=load)
        t.final.append(ft.flash_clean)
        if name != files[0]:                        # the shapes of the games so far
            t.final.append(ft.expect_glyphs(*games[:files.index(name)]))
        t.run()
        if failed(t, "typing " + name):
            return 1
        print("  %-12s %s" % (name, t.summary(dp)))
        sizes.append("%s %d + %d" % (name.split(".")[0], t.result_fcp - fcp0, t.data - dp))
        load, dp, fcp0 = os.path.join(b.out, run + ".flash"), t.data, t.result_fcp
    # --- the name, typed like the rest ---------------------------------------
    title = "+".join(games).upper()[:ft.imageid.NAME]
    n = ft.Session(b, "games-title", load=load)
    n.t("TITLE " + title, "ok", extra=100)
    n.final.append(ft.flash_clean)
    n.final.append(ft.expect_erases(0))
    n.run()
    if failed(n, "TITLE " + title):
        return 1
    image = n.result.flash
    kernel = open(os.path.join(a.build, "forth-16k.bin"), "rb").read()
    ctop = sy["CTOP"]
    if len(image) != 0x4000 or len(kernel) != 0x4000:
        print("mkgames: an image is not 16384 bytes long")
        return 1
    if ft.kernel_changed(image, b):
        print("mkgames: the kernel's part of the image differs from forth-16k.bin")
        return 1
    shapes = ft.user_glyphs(image, b)
    if shapes != ft.game_glyphs(*games) or ft.user_glyphs(kernel, b) != b"\xff" * len(shapes):
        print("mkgames: the user's characters in the image are not those of the games' files, or "
              "forth-16k.bin has some")
        return 1
    defined = sum(shapes[k:k + 8] != b"\xff" * 8 for k in range(0, len(shapes), 8))
    if not kernel[ctop:] == b"\xff" * (0x4000 - ctop):
        print("mkgames: forth-16k.bin is not blank behind the kernel")
        return 1
    blocks, fcp = n.result.chain()
    crc, found, name, version = ft.imageid.identify(image)
    if (found, name, version) != (ctop, title, len(blocks)) or fcp != t.result_fcp:
        print("mkgames: imageid.py reads kernel end %r, name %r, version %r; expected 0x%04X, %r, %d"
              % (found, name, version, ctop, title, len(blocks)))
        return 1
    with open(out, "wb") as f:
        f.write(image)

    # --- a board that has only the image ------------------------------------
    s = ft.Session(b, "games-boot", load=out, to=sy["VTOP"])
    s.codes = set().union(*(ft.GAME_CODES[g] for g in games))
    esc = lambda v, rows: None if any("ok" in r for r in rows) and \
        v["mem"][1][sy["vid_blink"] - v["mem"][0]] == sy["VID_BLINK"] else "the game did not end with Esc"
    s.t("' gkey drop")                              # (an unknown word would give an error)
    if "paddle" in games:
        s.page()
        s.keys("paddle\\r")
        s.now += 500
        s.look("PADDLE", ft.paddle_court(b))
        s.keys("\\e")
        s.now += 200
        s.look("Esc in PADDLE", esc)
    if "blocks" in games:
        s.page()
        s.keys("blocks\\r")
        s.now += 900
        s.look("BLOCKS", ft.blocks_help(b))
        s.keys("2")
        s.now += 300
        s.look("BLOCKS for two", ft.blocks_frame(b, 2))
        s.keys("\\e")
        s.now += 300
        s.look("Esc in BLOCKS", esc)
    if "trails" in games:
        s.page()
        s.keys("trails\\r")
        s.now += 300
        s.look("TRAILS", ft.trails_field(b, ["0", "0"]))
        s.keys("\\e")
        s.now += 1200
        s.look("Esc in TRAILS", esc)
    if "cave" in games:
        s.page()
        s.keys("cave\\r")
        s.now += 400
        found = []                                  # (the cave moves: one of three looks must be good)
        for k in range(3):
            s.look("CAVE", ft.cave_flying(b, found))
            s.now += 12
        s.look("CAVE", lambda v, rows: None if None in found else "; ".join(found))
        s.keys("\\e")
        s.now += 200
        s.look("Esc in CAVE", esc)
    s.final.append(ft.expect_erases(0))
    s.final.append(lambda res: None if res.flash == image else "the flash changed while the games ran")
    s.run()
    if failed(s, "the start from the image"):
        os.remove(out)
        return 1
    words = t.result.words()
    print("  %s: name %s, version %d, CRC %s; kernel 0..0x%04X as in forth-16k.bin but for %d user's "
          "characters (GLYPH!) in the %d at 0x%04X, %d saved words in "
          "0x%04X..0x%04X (bytes of flash "
          "+ variable space: %s; in all %d + %d), %d bytes of flash and %d of variable space free; "
          "%s start from a fresh boot"
          % (out, name, version, crc, ctop, defined, ft.USER_N, b.uglyph, len(words), b.ftop, fcp,
             ", ".join(sizes), fcp - b.ftop,
             dp - sy["DPP"],
             0x4000 - 8 - fcp, sy["VTOP"] - sy["PAD_GAP"] - dp,
             ", ".join(g.upper() for g in games[:-1]) + (" and " if games[1:] else "") + games[-1].upper()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
