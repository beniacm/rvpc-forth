#!/usr/bin/env python3
# mkgfx.py - make gfx.inc: the graphics glyphs for character codes
#            0x80..0x8F and the room for the user's characters, 0x90..0x9F
#
# Part of the RVPC Forth terminal firmware.  GPL-3.0-only, see main.S.
# Copyright (C) 2026 the rvpc-forth authors
#
# Usage:  python3 -I tools/mkgfx.py > gfx.inc        ("make gfx")
#         python3 -I tools/mkgfx.py --table          the list of codes
#         python3 -I tools/mkgfx.py --forth blocks   the lines that give a
#                                                    game of the Forth its
#                                                    shapes (blocks, trails)
#
# The image has only the 16 quarter blocks.  The 16 codes behind them
# belong to the user: gfx.inc leaves them erased (0xFF, a full block), and
# a program of the Forth (../forth) gives them shapes with its word GLYPH!.
# The shapes that the example games of the Forth (../forth/examples) draw
# with are described here too, and "--forth" prints them as the lines of
# the games' sources.  The arrow of the Forth's listings is here as well;
# mkfont.py puts it into font.inc as the glyph of code 0x7F.
#
# The glyphs are plain geometric shapes, described below either by a rule
# (a function of the pixel position) or by a picture.  None is taken from
# an existing font.  A cell is 8 x 8 pixels; x runs 0..7 from the left, y
# 0..7 from the top.
#
#   0x80 + m   quadrant blocks; m is a bit mask: 1 = upper left, 2 = upper
#              right, 4 = lower left, 8 = lower right.  0x80 is blank,
#              0x8F the full block, 0x85 / 0x8A the left / right half,
#              0x83 / 0x8C the upper / lower half.
#   0x90..0x9F the user's characters (TERM_USR_N of them), erased
#
# Shapes for the user's characters, as the games define them:
#   dots(m)    round dots in the quarters of the cell; m as for 0x80 + m.
#              Each is the quadrant block with the four corner pixels of
#              every quarter left out.  (paddle.fth works them out itself
#              and puts them at 0x90 + m.)
#   SHAPES     a block with a gap around it, a hollow box, a ball, a ring,
#              a diagonal cross; lines, 2 pixels wide, through the centre
#              of the cell, so that they join across neighbouring cells
#              (vertical, horizontal), and the four corners of such lines
#   GAME_GLYPHS  which of them blocks.fth and trails.fth put where
#
# The number of glyphs in gfx.inc is TERM_GFX_N in rvpc.inc (gfx.inc checks
# it), the number of the user's characters is TERM_USR_N: the terminal
# shows the codes 0x80 .. 0x80 + TERM_GFX_N + TERM_USR_N - 1.
#
# Output format as font.inc: 8 bytes per glyph, top row first, bit 0 = the
# leftmost pixel.  (GLYPH! of the Forth takes the rows with bit 7 = the
# leftmost pixel, as a number written in binary shows them: forth_rows.)

import sys

FIRST = 0x80
USER = 0x90                 # the first of the user's characters
USER_N = 16


def rule(fn):
    return ["".join("#" if fn(x, y) else "." for x in range(8)) for y in range(8)]


def quadrant(m):
    return rule(lambda x, y: m >> ((x >= 4) + 2 * (y >= 4)) & 1)


def dots(m):
    return rule(lambda x, y: m >> ((x >= 4) + 2 * (y >= 4)) & 1 and not (x % 4 in (0, 3) and y % 4 in (0, 3)))


def lines(m):
    def fn(x, y):
        cx, cy = x in (3, 4), y in (3, 4)
        return ((cx and cy) or (m & 1 and cx and y < 3) or (m & 2 and cx and y > 4)
                or (m & 4 and cy and x < 3) or (m & 8 and cy and x > 4))
    return rule(fn)


def flip(g, h=False, v=False):
    g = [r[::-1] for r in g] if h else list(g)
    return g[::-1] if v else g


def pic(text):
    g = text.split()
    assert len(g) == 8 and all(len(r) == 8 and set(r) <= set(".#") for r in g), text
    return g


BALL = pic("""
    ..####..
    .######.
    ########
    ########
    ########
    ########
    .######.
    ..####..""")

RING = pic("""
    ..####..
    .##..##.
    ##....##
    ##....##
    ##....##
    ##....##
    .##..##.
    ..####..""")

ARROW_UP = pic("""
    ...##...
    ..####..
    .######.
    ########
    ...##...
    ...##...
    ...##...
    ...##...""")

# The arrow down: the glyph of code 0x7F in font.inc (mkfont.py takes it
# from here).  The Forth's listings show it when they wait for a key.
ARROW_DOWN = flip(ARROW_UP, v=True)

# the lines' arms, as lines() takes them
UP, DOWN, LEFT, RIGHT = 1, 2, 4, 8

# The shapes of the games: key, what the games' sources call it, glyph.
SHAPES = {
    "block": ("a block with a gap around it", rule(lambda x, y: 1 <= x <= 6 and 1 <= y <= 6)),
    "box": ("a hollow box", rule(lambda x, y: 0 < x < 7 and 0 < y < 7 and (x in (1, 6) or y in (1, 6)))),
    "ball": ("a ball", BALL),
    "ring": ("a ring", RING),
    "cross": ("a diagonal cross", rule(lambda x, y: 6 <= x + y <= 8 or -1 <= x - y <= 1)),
    "vline": ("a vertical line", lines(UP | DOWN)),
    "hline": ("a horizontal line", lines(LEFT | RIGHT)),
    "down-left": ("a corner of lines, down and left", lines(DOWN | LEFT)),
    "up-left": ("a corner of lines, up and left", lines(UP | LEFT)),
    "down-right": ("a corner of lines, down and right", lines(DOWN | RIGHT)),
    "up-right": ("a corner of lines, up and right", lines(UP | RIGHT)),
}

# Which user character each game gives which shape.  blocks.fth and
# trails.fth are saved together in one image, so a code never has two
# shapes: trails.fth defines the two shapes it shares with blocks.fth
# again, at the same codes, and takes the next free codes for its own.
# (The corners keep their order: EDGE of blocks.fth counts on the right
# corner being 2 below the left one.)
GAME_GLYPHS = {
    "blocks": [(144, "block"), (145, "box"), (146, "vline"), (147, "hline"),
               (148, "down-left"), (149, "up-left"), (150, "down-right"), (151, "up-right")],
    "trails": [(144, "block"), (145, "box"), (152, "ball"), (153, "ring"), (154, "cross")],
}

QUAD_NAMES = ["upper left", "upper right", "lower left", "lower right"]


def mask_name(m, names, none, every):
    if m == 0:
        return none
    if m == 15:
        return every
    return ", ".join(n for k, n in enumerate(names) if m >> k & 1)


def glyphs():
    """The glyphs of gfx.inc: (name, rows) from code 0x80 on."""
    out = []
    for m in range(16):
        out.append(("quadrants: " + mask_name(m, QUAD_NAMES, "none (blank)", "all (full block)"),
                    quadrant(m)))
    return out


def font_bytes(rows):
    """The 8 bytes of a glyph as the font tables hold them: bit 0 = the
    leftmost pixel."""
    return bytes(int(r[::-1].replace("#", "1").replace(".", "0"), 2) for r in rows)


def forth_rows(rows):
    """The 8 row values of a glyph as GLYPH! of the Forth takes them: bit
    7 = the leftmost pixel."""
    return [int(r.replace("#", "1").replace(".", "0"), 2) for r in rows]


def forth_lines(game):
    """The lines of a game's source that give its characters their shapes:
    a comment and a line with GLYPH! for each."""
    out = []
    for code, key in GAME_GLYPHS[game]:
        name, rows = SHAPES[key]
        out.append("\\ Character %d: %s." % (code, name))
        out.append(" ".join("$%02X" % v for v in forth_rows(rows)) + " %d GLYPH!" % code)
    return out


def main():
    g = glyphs()
    if sys.argv[1:] == ["--table"]:
        print("0x7F  arrow down (in font.inc)")
        for n, (name, _) in enumerate(g):
            print("0x%02X  %s" % (FIRST + n, name))
        print("0x%02X..0x%02X  the user's characters; as the games of the Forth define them:"
              % (USER, USER + USER_N - 1))
        print("  paddle.fth  0x90 + m  round dots: the quarters m as for 0x80 + m")
        for game in sorted(GAME_GLYPHS):
            for code, key in GAME_GLYPHS[game]:
                print("  %s.fth  0x%02X  %s" % (game, code, SHAPES[key][0]))
        return
    if len(sys.argv) == 3 and sys.argv[1] == "--forth" and sys.argv[2] in GAME_GLYPHS:
        print("\n".join(forth_lines(sys.argv[2])))
        return
    if sys.argv[1:]:
        sys.exit("usage: mkgfx.py [--table | --forth blocks | --forth trails] > gfx.inc")
    out = []
    out.append("# gfx.inc - GENERATED by tools/mkgfx.py, do not edit.")
    out.append("#")
    out.append("# 8x8 graphics glyphs for characters 0x80..0x%02X, 8 bytes per glyph (%d"
               % (FIRST + len(g) - 1, 8 * len(g)))
    out.append("# bytes), directly behind font.inc, and behind them the room for the")
    out.append("# user's characters 0x%02X..0x%02X.  The shapes are described in mkgfx.py."
               % (USER, USER + USER_N - 1))
    out.append("# Copyright (C) 2026 the rvpc-forth authors.  GPL-3.0-only.")
    out.append("#")
    out.append("# Bit 0 = leftmost pixel.  The picture in each comment is in screen order.")
    out.append("")
    out.append("    .if TERM_GFX_N != %d || TERM_USR_N != %d" % (len(g), USER_N))
    out.append("    .error \"TERM_GFX_N or TERM_USR_N in rvpc.inc is not what gfx.inc has\"")
    out.append("    .endif")
    out.append("")
    for n, (name, rows) in enumerate(g):
        out.append("    # 0x%02X  %s" % (FIRST + n, name))
        for value, r in zip(font_bytes(rows), rows):
            out.append("    .byte 0x%02X    # %s" % (value, r))
    out.append("    # 0x%02X..0x%02X  the user's characters: erased flash, so that they can be"
               % (USER, USER + USER_N - 1))
    out.append("    # written later (GLYPH! of the Forth).  Until then each shows as a full")
    out.append("    # block.")
    out.append("    .fill 8 * TERM_USR_N, 1, 0xFF")
    out.append("")
    sys.stdout.write("\n".join(out))


if __name__ == "__main__":
    main()
