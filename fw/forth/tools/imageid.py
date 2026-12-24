#!/usr/bin/env python3
# imageid.py - what a flash image of RVPC eForth is called
#
# Part of RVPC eForth.  GPL-3.0-only, see main.S.
#
# usage: python3 tools/imageid.py FILE.bin ...
#
# Prints, for each file: the CRC-32 (the one of zlib) of the image, padded
# with 0xFF to the 16384 bytes of the flash, and the name and the version
# of the program in it - or that it is not an image of this Forth.
#
#   - The kernel ends at an address A that is a multiple of 64.  Its last
#     four bytes, A-4 .. A-1, are "RVF1".
#   - A .. A+15 is the name: 1 to 16 characters 0x21 .. 0x7E, the rest
#     0xFF.  All 0xFF: no name.  (The word TITLE writes it.)
#   - At A+16 the chain of saved blocks begins.  The version is the number
#     of blocks in it: 0 for a kernel alone, one more with every SAVE and
#     APP!, less when a MARKER forgets blocks.  See version() for the walk.
#
# A is found by trying 64, 128, ...: the mark must be below it, and the
# cell at A+16 must be one that a chain can begin with.
#
# Exit status 0 = every file is an image of this Forth, 1 = not, 2 = a
# file could not be read or is longer than the flash.

import sys
import zlib

SIZE = 0x4000               # the flash of the CH32V003
MAGIC = b"RVF1"
NAME = 16                   # bytes of the name field


def pad(data):
    return data + b"\xff" * (SIZE - len(data))


def cell(im, x):
    return im[x] | im[x + 1] << 8


def block(x, n):
    """True if a block at x may end at n: the "next" of a block that counts."""
    return x < n <= SIZE and n % 4 == 0


def find(im):
    """The end of the kernel, or None."""
    for a in range(64, SIZE - NAME, 64):
        n = cell(im, a + NAME)
        if im[a - 4:a] == MAGIC and (n in (0, 0xFFFF) or block(a + NAME, n)):
            return a
    return None


def name(im, a):
    """The name, "" for none, None if the field holds something else."""
    f = im[a:a + NAME].rstrip(b"\xff")
    if all(0x21 <= c <= 0x7E for c in f):
        return f.decode("ascii")
    return None


def version(im, a):
    """Walk the chain the way the kernel does at a start (FSCAN)."""
    x, v = a + NAME, 0
    while x < SIZE:
        n = cell(im, x)
        if n == 0:                      # a seal: on at the next page
            x = (x | 63) + 1
        elif block(x, n):               # a block that counts
            x, v = n, v + 1
        else:                           # erased flash, or anything else
            break
    return v


def identify(data):
    """(crc, a, name, version) of an image; a is None if it is not one."""
    im = pad(data)
    crc = "%08X" % zlib.crc32(im)
    a = find(im)
    if a is None:
        return crc, None, None, None
    return crc, a, name(im, a), version(im, a)


def main():
    if len(sys.argv) < 2:
        print("usage: imageid.py FILE.bin ...")
        return 2
    rc = 0
    for path in sys.argv[1:]:
        try:
            data = open(path, "rb").read()
        except OSError as e:
            print("%s: %s" % (path, e.strerror))
            return 2
        if len(data) > SIZE:
            print("%s: longer than the flash (%d bytes)" % (path, SIZE))
            return 2
        crc, a, nm, ver = identify(data)
        if a is None:
            print("%s: CRC %s, not an image of RVPC eForth" % (path, crc))
            rc = 1
        else:
            print("%s: CRC %s, %s, version %d (kernel to 0x%04X)" % (
                path, crc, "name " + nm if nm else "no name" if nm == "" else "bad name", ver, a))
    return rc


if __name__ == "__main__":
    sys.exit(main())
