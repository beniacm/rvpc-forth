#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Crop and enlarge a PNG written by ch32emu (python3 stdlib only).

usage: pngzoom.py IN.png OUT.png X Y W H [SCALE_X [SCALE_Y]]

ch32emu frames have one pixel per CPU cycle horizontally and one per scan
line vertically; this tool cuts out a region and scales it up by integer
factors so that single pixels and line-to-line jitter can be inspected.
"""
import struct
import sys
import zlib


def read_png(path):
    data = open(path, "rb").read()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG file"
    pos, idat, hdr = 8, b"", None
    while pos < len(data):
        n, typ = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        if typ == b"IHDR":
            hdr = struct.unpack(">IIBBBBB", body)
        elif typ == b"IDAT":
            idat += body
        pos += 12 + n
    w, h, depth, ctype = hdr[:4]
    assert ctype == 0 and depth in (1, 2, 4, 8), "only greyscale PNGs from ch32emu"
    raw = zlib.decompress(idat)
    rowb = 1 + (w * depth + 7) // 8
    rows = []
    for y in range(h):
        r = raw[y * rowb:(y + 1) * rowb]
        assert r[0] == 0, "only filter type 0 is supported"
        px = []
        for x in range(w):
            bit = x * depth
            v = (r[1 + bit // 8] >> (8 - depth - bit % 8)) & ((1 << depth) - 1)
            px.append(v * 255 // ((1 << depth) - 1))
        rows.append(px)
    return w, h, rows


def write_png(path, rows):
    h, w = len(rows), len(rows[0])
    raw = b"".join(b"\0" + bytes(r) for r in rows)

    def chunk(typ, body):
        return (struct.pack(">I", len(body)) + typ + body +
                struct.pack(">I", zlib.crc32(typ + body) & 0xFFFFFFFF))

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)))
        f.write(chunk(b"IDAT", zlib.compress(raw, 9)))
        f.write(chunk(b"IEND", b""))


def main(argv):
    if len(argv) < 7:
        sys.exit(__doc__)
    x0, y0, cw, ch = (int(a) for a in argv[3:7])
    sx = int(argv[7]) if len(argv) > 7 else 1
    sy = int(argv[8]) if len(argv) > 8 else sx
    w, h, rows = read_png(argv[1])
    out = []
    for y in range(y0, min(y0 + ch, h)):
        line = []
        for x in range(x0, min(x0 + cw, w)):
            line.extend([rows[y][x]] * sx)
        out.extend([line] * sy)
    write_png(argv[2], out)


if __name__ == "__main__":
    main(sys.argv)
