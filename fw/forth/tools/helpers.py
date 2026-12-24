#!/usr/bin/env python3
# helpers.py - list the kernel's inner words that have no name in the
#              dictionary, with their addresses in one build
#
# Part of RVPC eForth.  GPL-3.0-only, see main.S.
#
# usage: python3 -I tools/helpers.py NM forth.elf forth.S > helpers.txt
#
# In forth.S such a word keeps its head as a comment in front of its label:
#       # Head NOFLAGS, "NUMBER?"
#   NUMBQ:
# The names come from there, the addresses from the symbols of the ELF
# file, so the list always fits the build it lies next to.  One line per
# word: "&$1720 NUMBER?", the address in the form that the Forth takes as
# "the word at this address" (README, "Inner words by address"); sorted by
# name.  Words that were not assembled into this build are left out.

import re
import subprocess
import sys


def main():
    nm, elf, src = sys.argv[1:4]
    syms = {}
    for line in subprocess.run([nm, elf], capture_output=True, text=True, check=True).stdout.splitlines():
        f = line.split()
        if len(f) == 3:
            syms[f[2]] = int(f[0], 16)
    out, name = [], None
    for line in open(src, encoding="utf-8"):
        m = re.match(r'\s*#\s*head\s+[\w+|]+\s*,\s*"(.*)"', line, re.I)
        if m:
            name = m.group(1).replace('\\"', '"').replace("\\\\", "\\")
            continue
        m = re.match(r"([A-Za-z_]\w*):", line)
        if m and name is not None:
            if m.group(1) in syms:
                out.append((name, syms[m.group(1)]))
            name = None
        elif name is not None and line.strip() and not line.lstrip().startswith("#"):
            name = None                 # a head without a label behind it
    for name, addr in sorted(out):
        print("&$%04X %s" % (addr, name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
