#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Sanity checks on the two RVMON frames written by the oracle test.

usage: check_frames.py BOOT.png KEYS.png

Checks that both frames have the same geometry, that the start-up frame
contains a plausible amount of text, that repeated scan lines line up to
within the interrupt jitter (straight columns), and that the two frames
differ only in the last text row (the prompt line, where the typed keys
are echoed).  python3 standard library only.
"""
import struct
import sys
import zlib


def read_png(path):
    data = open(path, "rb").read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        sys.exit("%s: not a PNG file" % path)
    pos, idat, hdr = 8, b"", None
    while pos < len(data):
        n, typ = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        if zlib.crc32(typ + body) & 0xFFFFFFFF != struct.unpack(">I", data[pos + 8 + n:pos + 12 + n])[0]:
            sys.exit("%s: bad CRC in chunk %r" % (path, typ))
        if typ == b"IHDR":
            hdr = struct.unpack(">IIBBBBB", body)
        elif typ == b"IDAT":
            idat += body
        pos += 12 + n
    w, h, depth, ctype = hdr[:4]
    raw = zlib.decompress(idat)
    rowb = 1 + (w * depth + 7) // 8
    top = (1 << depth) - 1
    rows = []
    for y in range(h):
        r = raw[y * rowb + 1:(y + 1) * rowb]
        # a pixel is "lit" when it has the brightest value (video high)
        rows.append([x for x in range(w)
                     if (r[x * depth // 8] >> (8 - depth - x * depth % 8)) & top == top])
    return w, h, rows


def main():
    w1, h1, boot = read_png(sys.argv[1])
    w2, h2, keys = read_png(sys.argv[2])
    ok = True

    def check(cond, text):
        nonlocal ok
        print("  %s  %s" % ("ok  " if cond else "FAIL", text))
        ok = ok and cond

    check((w1, h1) == (w2, h2), "both frames are %dx%d (cycles x scan lines)" % (w1, h1))
    lit = sum(len(r) for r in boot)
    lit_lines = [y for y, r in enumerate(boot) if r]
    check(lit > 5000, "start-up frame has %d lit pixel-cycles on %d scan lines"
          % (lit, len(lit_lines)))

    # Every glyph row is drawn on several consecutive scan lines.  Two
    # adjacent scan lines with the same pattern differ only by the interrupt
    # latency of that line, so their offset measures the jitter.
    def shape(r):
        return tuple(x - r[0] for x in r)

    jit = [abs(boot[y][0] - boot[y + 1][0]) for y in range(h1 - 1)
           if boot[y] and boot[y + 1] and shape(boot[y]) == shape(boot[y + 1])]
    check(len(jit) > 50 and max(jit) <= 8,
          "straight columns: %d pairs of repeated scan lines, horizontal offset "
          "max %d cycles, mean %.1f (one pixel is 4 cycles)"
          % (len(jit), max(jit) if jit else -1, sum(jit) / max(len(jit), 1)))

    left = min(r[0] for r in boot if r)
    right = max(r[-1] for r in boot if r)
    check(right < w1 - 60, "text spans x=%d..%d, ends before the next HSync at %d"
          % (left, right, w1))

    # compare the frames with the jitter taken out
    diff = [y for y in range(h1) if shape(boot[y] or [0]) != shape(keys[y] or [0])
            or bool(boot[y]) != bool(keys[y])]
    check(bool(diff), "the frame after typing differs from the start-up frame")
    if diff:
        span = diff[-1] - diff[0] + 1
        check(span <= 34 and diff[0] > lit_lines[0] + 400,
              "differences are confined to scan lines %d..%d (one text row at the bottom)"
              % (diff[0], diff[-1]))
        added = sum(len(keys[y]) - len(boot[y]) for y in diff)
        check(added > 300, "the prompt row gained %d lit pixel-cycles (echoed keys)" % added)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
