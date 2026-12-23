# RVPC eForth

A Forth for the [Olimex RVPC](https://github.com/OLIMEX/RVPC), the one-euro
RISC-V computer: a WCH CH32V003 (RV32EC, 48 MHz, 16 KB flash, 2 KB RAM) with a
VGA connector and a PS/2 keyboard socket. The Forth uses the board's own
screen and keyboard as its console. No serial port and no PC are needed once
it is flashed.

It is based on [RV003eForth](https://codeberg.org/wost/RV003eForth) by
Wolfgang Strauß, with new console drivers and a changed dictionary.

## Status

**Developed and tested in the simulator in `emu/`; not yet confirmed on real
hardware.** The image has been written to a real RVPC and read back
correctly, but whether a monitor accepts the picture and whether the keyboard
works on the board is still open. Cycle timing in the simulator is a model,
not a measurement. Expect to adjust the timing constants in
`fw/term/rvpc.inc`.

## What you get

- 31 x 18 characters at 56 Hz (default) or 23 x 18 at 75 Hz, 8 x 8 font.
- **New words go to RAM first.** Flash is written only when you say so:
  - `SAVE` appends all pending definitions to flash (no page erase).
  - `EMPTY` throws the pending definitions away.
  - `MARKER name` makes a word that forgets itself and everything saved
    after it.
  - `FACTORY-RESET` removes all saved words.
- Saved words are found again after power-on. A `SAVE` interrupted by a
  power cut is cleaned up at the next start.
- `SEE name` decompiles a word back to source; the Forth keeps no source text.
- `DO ?DO LOOP +LOOP I J LEAVE UNLOOP`, `/ MOD /MOD`, `PAGE`, `AT-XY`, paged
  `WORDS`, in addition to what RV003eForth has (`FOR NEXT`, `BEGIN UNTIL`,
  `IF ELSE THEN`, 32-bit cells, ...).
- `FAST` turns the screen off and gives the program the whole CPU; `SLOW`
  turns it back on. With the screen on, about a tenth of the CPU is left
  for Forth.
- Turnkey: `' word APP!` runs a saved word at power-on; Esc within the first
  second skips it.

Default build (31 columns): 10,944 bytes of the 16,384 are used, 5,440 are
free for saved words. RAM dictionary for unsaved words: 512 bytes.

## Building

Needs GNU binutils and gcc for RISC-V (the Debian/Ubuntu package
`gcc-riscv64-linux-gnu` is enough; the Makefiles pass `-march=rv32ec_zicsr`),
`make`, a C compiler for the simulator and Python 3 for the tests. Another
toolchain: `make CROSS=riscv-none-elf-`.

    make -C emu                 # the simulator
    make -C fw/forth            # the Forth, default build
    make -C fw/forth all4       # 31/23 columns x looped/unrolled pixel code
    make -C fw/forth test       # runs the Forth in the simulator

The outputs are in `fw/forth/build/31-looped/`:

- `forth-16k.bin` / `forth-16k.elf`: the whole 16 KB flash. **Use this
  one**: saved words of an older kernel do not fit a new kernel, so the
  rest of the flash has to be blank.
- `forth.bin` / `forth.elf`: the kernel alone.

`tools/fetch-refs.sh` fetches the two upstream projects into `refs/`. They
are needed only for the simulator's oracle tests, the benchmark against stock
eForth and for regenerating the font.

## Flashing

Any CH32V003 single-wire (SWIO) programmer works; the RVPC has a two-pin PGM
header (SWIO and GND). Write `forth-16k.bin` to address 0, or load
`forth-16k.elf` through a gdb server.

The RVPC runs at 5 V and pulls SWIO up to its supply. If your programmer is
not 5 V tolerant, power the board from the programmer's 3.3 V instead while
flashing, with the keyboard unplugged.

The PS/2 clock shares its pin with SWIO. The firmware leaves the debug
interface enabled, so the board can be reflashed at any time.

## Layout

| Path | What |
| --- | --- |
| `fw/term/` | Console drivers in assembly: VGA text video, PS/2 keyboard, terminal. Also builds as a stand-alone terminal test (`make -C fw/term`). |
| `fw/forth/` | The Forth: `forth.S` (modified RV003eForth) and `main.S` (memory map). |
| `emu/` | `ch32emu`, a CH32V003 / RVPC simulator: CPU, timers, flash, a VGA "monitor" that writes PNGs, a PS/2 keyboard. See `emu/README.md`. |
| `tools/` | `fetch-refs.sh`. |

The changes made to RV003eForth are listed at the top of `fw/forth/forth.S`.

## Credits and licence

GNU General Public License, version 3 (see `LICENSE`; the simulator is
GPL-3.0-or-later).

- The Forth kernel is RV003eForth, Copyright (C) 2026 Wolfgang Strauß, which
  is based on MSP430eForth by Dr. Chen-Hanson Ting.
- The video and keyboard drivers and the font are derived from the RVPC
  software, Copyright (c) 2024 Olimex Ltd and Curtis Whitley.

This project is not affiliated with Olimex or with the RV003eForth author.
