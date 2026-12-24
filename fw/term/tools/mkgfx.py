#!/usr/bin/env python3
# mkgfx.py - make gfx.inc: 64 graphics glyphs for character codes 0x80..0xBF
#
# Part of the RVPC Forth terminal firmware.  GPL-3.0-only, see main.S.
# Copyright (C) 2026 the rvpc-forth authors
#
# Usage:  python3 -I tools/mkgfx.py > gfx.inc        ("make gfx")
#         python3 -I tools/mkgfx.py --table          the list of codes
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
#   0x90 + m   lines, 2 pixels wide, through the centre of the cell, so
#              that they join across neighbouring cells; m is a bit mask
#              of the arms: 1 = up, 2 = down, 4 = left, 8 = right.
#              0x93 vertical, 0x9C horizontal, 0x9A 0x96 0x99 0x95 the
#              corners, 0x9B 0x97 0x9E 0x9D the tees, 0x9F the cross,
#              0x90 a dot, 0x91 0x92 0x94 0x98 line ends.
#   0xA0..     see TABLE below.
#
# Output format as font.inc: 8 bytes per glyph, top row first, bit 0 = the
# leftmost pixel.

import sys

FIRST = 0x80


def rule(fn):
    return ["".join("#" if fn(x, y) else "." for x in range(8)) for y in range(8)]


def quadrant(m):
    return rule(lambda x, y: m >> ((x >= 4) + 2 * (y >= 4)) & 1)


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


ROUND = pic("""
    ........
    ........
    ........
    .....###
    ....####
    ...###..
    ...##...
    ...##...""")                # an arc from the bottom to the right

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

ARROW_LEFT = pic("""
    ...#....
    ..##....
    .###....
    ########
    ########
    .###....
    ..##....
    ...#....""")

HEART = pic("""
    .##..##.
    ########
    ########
    ########
    .######.
    ..####..
    ...##...
    ........""")

DIAMOND = pic("""
    ...##...
    ..####..
    .######.
    ########
    ########
    .######.
    ..####..
    ...##...""")

CLUB = pic("""
    ...##...
    ..####..
    ..####..
    ##.##.##
    ########
    ##.##.##
    ...##...
    ..####..""")

SPADE = pic("""
    ...##...
    ..####..
    .######.
    ########
    ########
    ##.##.##
    ...##...
    ..####..""")

BRICKS = pic("""
    ########
    ...#....
    ...#....
    ...#....
    ########
    .......#
    .......#
    .......#""")

# code, name, glyph - in the order of the codes from 0xA0
TABLE = [
    ("round corner, arms down and right", ROUND),
    ("round corner, arms down and left", flip(ROUND, h=True)),
    ("round corner, arms up and right", flip(ROUND, v=True)),
    ("round corner, arms up and left", flip(ROUND, h=True, v=True)),
    ("light shade (1 pixel in 4)", rule(lambda x, y: y % 2 == 0 and (x + y) % 4 == 0)),
    ("medium shade (checkerboard)", rule(lambda x, y: (x + y) % 2 == 0)),
    ("ball", BALL),
    ("ring", RING),
    ("diagonal, bottom left to top right", rule(lambda x, y: 6 <= x + y <= 8)),
    ("diagonal, top left to bottom right", rule(lambda x, y: -1 <= x - y <= 1)),
    ("diagonal cross", rule(lambda x, y: 6 <= x + y <= 8 or -1 <= x - y <= 1)),
    ("dotted vertical line", rule(lambda x, y: x in (3, 4) and y % 4 < 2)),
    ("triangle, lower right", rule(lambda x, y: x + y >= 7)),
    ("triangle, lower left", rule(lambda x, y: y >= x)),
    ("triangle, upper right", rule(lambda x, y: x >= y)),
    ("triangle, upper left", rule(lambda x, y: x + y <= 7)),
    ("bar at the left edge", rule(lambda x, y: x < 2)),
    ("bar at the right edge", rule(lambda x, y: x > 5)),
    ("bar at the top edge", rule(lambda x, y: y < 2)),
    ("bar at the bottom edge", rule(lambda x, y: y > 5)),
    ("arrow up", ARROW_UP),
    ("arrow down", flip(ARROW_UP, v=True)),
    ("arrow left", ARROW_LEFT),
    ("arrow right", flip(ARROW_LEFT, h=True)),
    ("heart", HEART),
    ("diamond", DIAMOND),
    ("club", CLUB),
    ("spade", SPADE),
    ("block with a gap around it", rule(lambda x, y: 1 <= x <= 6 and 1 <= y <= 6)),
    ("hollow box", rule(lambda x, y: 0 < x < 7 and 0 < y < 7 and (x in (1, 6) or y in (1, 6)))),
    ("thick vertical bar", rule(lambda x, y: 2 <= x <= 5)),
    ("bricks", BRICKS),
]

QUAD_NAMES = ["upper left", "upper right", "lower left", "lower right"]
ARM_NAMES = ["up", "down", "left", "right"]


def mask_name(m, names, none, every):
    if m == 0:
        return none
    if m == 15:
        return every
    return ", ".join(n for k, n in enumerate(names) if m >> k & 1)


def glyphs():
    out = []
    for m in range(16):
        out.append(("quadrants: " + mask_name(m, QUAD_NAMES, "none (blank)", "all (full block)"),
                    quadrant(m)))
    for m in range(16):
        out.append(("line arms: " + mask_name(m, ARM_NAMES, "none (dot)", "all (cross)"),
                    lines(m)))
    out += TABLE
    assert len(out) == 64
    return out


def main():
    g = glyphs()
    if sys.argv[1:] == ["--table"]:
        for n, (name, _) in enumerate(g):
            print("0x%02X  %s" % (FIRST + n, name))
        return
    if sys.argv[1:]:
        sys.exit("usage: mkgfx.py [--table] > gfx.inc")
    out = []
    out.append("# gfx.inc - GENERATED by tools/mkgfx.py, do not edit.")
    out.append("#")
    out.append("# 8x8 graphics glyphs for characters 0x80..0xBF, 8 bytes per glyph (512")
    out.append("# bytes), directly behind font.inc.  The shapes are described in mkgfx.py.")
    out.append("# Copyright (C) 2026 the rvpc-forth authors.  GPL-3.0-only.")
    out.append("#")
    out.append("# Bit 0 = leftmost pixel.  The picture in each comment is in screen order.")
    out.append("")
    for n, (name, rows) in enumerate(g):
        out.append("    # 0x%02X  %s" % (FIRST + n, name))
        for r in rows:
            value = int(r[::-1].replace("#", "1").replace(".", "0"), 2)
            out.append("    .byte 0x%02X    # %s" % (value, r))
    out.append("")
    sys.stdout.write("\n".join(out))


if __name__ == "__main__":
    main()
