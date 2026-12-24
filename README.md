# RVPC eForth

A Forth for the [Olimex RVPC](https://github.com/OLIMEX/RVPC), the one-euro
RISC-V computer: a WCH CH32V003 (RV32EC, 48 MHz, 16 KB flash, 2 KB RAM) with a
VGA connector and a PS/2 keyboard socket. The Forth uses the board's own
screen and keyboard as its console. No serial port and no PC are needed once
it is flashed.

It is based on [RV003eForth](https://codeberg.org/wost/RV003eForth) by
Wolfgang Strauß, with new console drivers and a changed dictionary.

## Status

**Runs on a real RVPC** (default 31-column build, VGA monitor and PS/2
keyboard). Everything else was developed and tested in the simulator in
`emu/`: the other three builds have not been tried on hardware, and cycle
timing in the simulator is a model, not a measurement. If a monitor does not
accept the picture, the timing constants are in `fw/term/rvpc.inc`.

The graphics characters, `BEEP`, the cursor keys, the example games and the
words described under "Words for games", "Machine code", "Recursion" and
"Inner words by address" were added after that run, and so were `LIST`, the
replacing of a word by typing it in again ("Changing a program") and the
new way of taking flash back. They have been tested in the simulator only,
not yet on hardware.

## What you get

- 31 x 18 characters at 56 Hz (default) or 23 x 18 at 75 Hz, 8 x 8 font.
- **New words go to RAM first.** Flash is written only when you say so:
  - `SAVE` appends all pending definitions to flash (no page erase).
  - `EMPTY` throws the pending definitions away.
  - `MARKER name` makes a word that forgets itself and everything saved
    after it. (What is saved from a marker on begins a new 64-byte page of
    the flash; up to 60 bytes are given up for that.)
  - `FACTORY-RESET` removes all saved words.
- Saved words are found again after power-on. A `SAVE` interrupted by a
  power cut is cleaned up at the next start.
- `SEE name` lists a word of your own as source that can be typed in again
  (the Forth keeps no source text). Of a kernel word it only says `kernel`.
  `LIST` does the same for all words that are not saved yet, `LIST name`
  for all words from `name` on.
- **A colon word typed in again replaces the old one** for every word that
  calls it, also for those in flash; see "Changing a program".
- `DO ?DO LOOP +LOOP I J LEAVE UNLOOP`, `/ MOD /MOD`, `PAGE`, `AT-XY`, paged
  `WORDS`, in addition to what RV003eForth has (`FOR NEXT`, `BEGIN UNTIL`,
  `IF ELSE THEN`, 32-bit cells, ...).
- 64 graphics characters (codes 128 to 191) for boxes, block pictures and
  games, `BEEP` for the buzzer, key codes for the cursor keys, and `SCR`,
  `CURSOR` and `RND` for games; see below.
- `CODE` ... `END-CODE` for words in machine code, `RECURSE`, and `&$1234`
  to call a kernel word that has no name by its address; see below.
- `FAST` turns the screen off and gives the program the whole CPU; `SLOW`
  turns it back on. With the screen on, about a tenth of the CPU is left
  for Forth.
- Turnkey: `' word APP!` runs a saved word at power-on; Esc within the first
  second skips it.

Default build (31 columns): 12,544 bytes of the 16,384 are used, 3,840 are
free for saved words (2,368 with the unrolled pixel code; 3,584 and 2,944 in
the 23-column builds). RAM dictionary for unsaved words: 576 bytes, less 2
bytes for every colon word of your own, saved or not (768 in the 23-column
builds). An input line holds 64 characters. The kernel has 171 words with a
name; 130 of them are ANS Forth names. Some of those differ from the
standard: `,` and `C,` compile into the dictionary,
not at `HERE` (which belongs to the variable space, as `ALLOT` does);
`<# # #S #>` work on one cell, not on a double number; `.` prints its blank
in front of the number; `ACCEPT` leaves the address on the stack; `DUMP`
takes only an address; `CREATE` has no `DOES>`.

## Changing a program

The Forth keeps no source text. But it can show every word of yours as text
that can be typed in again, and a colon word that is typed in again takes
the place of the old one. So a word is changed much as a line is in BASIC:

1. `LIST` shows the words that are still in RAM, the oldest first.
   `LIST name` shows all words from `name` to the newest one, saved or not:
   `LIST NOPADDLE` is the whole of `paddle.fth`. When the screen is full
   the listing waits; a key goes on, Esc ends it. `SEE name` shows one
   word.
2. Type the word in again, with the change: `: NAME ... ;`. The Forth
   answers `change NAME`. From now on every word that calls `NAME` runs the
   new one: words typed before or after, in RAM or in flash.
3. Run the program and see.
4. `SAVE` keeps the change, also over power-off. `EMPTY` or a reset goes
   back to what was saved last. A `MARKER` word goes back further: it
   removes everything after it, saved or not.

With `gamekit.fth` and `paddle.fth` saved:

    SEE SERVE
    : SERVE 15 BX ! 9 BY ! 0 DY ! 30 T ! ;  ok
    : SERVE 15 BX ! 4 BY ! 0 DY ! 30 T ! ; change SERVE ok
    PADDLE             \ the ball now starts in row 4 (Esc ends the game)
    LIST
    : SERVE 15 BX ! 4 BY ! 0 DY ! 30 T ! ;  ok
    SAVE               \ keep it; EMPTY instead brings the old game back

What to know:

- Only colon words are replaced, and only your own. A variable, a constant,
  a table or a `CODE` word typed in again hides the old one from then on,
  as in any Forth (`reDef NAME`); words compiled before keep the old one.
  The same goes for a new word with the name of a kernel word.
- Inside its own definition the name still means the version before:
  `: STEP STEP 440 10 BEEP ;` is the old `STEP` with a tone added.
  `RECURSE` calls the new one. `SEE` shows such a call of the old version
  as `&$` and its address. For an unsaved word that is an address in RAM,
  which `SAVE` changes: type such a line in again only before the `SAVE`.
- If the new definition has an error, the old word stays. The rest of the
  definition is then skipped up to its `;`, also when it goes on over more
  lines, so nothing of it is run as commands.
- The old version is not removed, it is only no longer called. Every
  version that was typed in keeps its room: in RAM until `EMPTY`, and
  `SAVE` writes all of them to flash, where they stay until a `MARKER` word
  made before them, or `FACTORY-RESET`, takes them away with everything
  after. `LIST` shows a replaced word once, where it first stood, in its
  newest version; `WORDS` shows the name once for every version.
- Every colon word of yours takes 2 bytes at the top of the RAM dictionary
  for as long as it exists, in RAM or in flash (the call table: a call goes
  through it). With `gamekit.fth` and `blocks.fth` saved (57 colon words)
  460 of the 576 bytes are left for new words. `RAM full` says that a
  definition did not fit; it is taken back, and nothing is lost.
- A call through the table takes 13 CPU cycles more (48 instead of 35 for
  an empty word, in the simulator). The games' inner words ran 3 to 8 %
  slower in the simulator; the games pace themselves with `MS`, so they
  play as before.
- A turnkey word (`APP!`) that was replaced and saved starts in its new
  version.

## Graphics characters

`code EMIT` shows them; they can also be stored straight into the screen
memory. The codes are given in hex. The shapes were drawn for this project
(`fw/term/tools/mkgfx.py` generates `fw/term/gfx.inc`).

| Codes | Shapes |
| --- | --- |
| 80-8F | quarter blocks: 80 + 1 (upper left) + 2 (upper right) + 4 (lower left) + 8 (lower right). 80 is empty, 8F is full |
| 90-9F | lines that join from cell to cell: 90 + 1 (up) + 2 (down) + 4 (left) + 8 (right). 93 vertical, 9C horizontal, 9A 96 99 95 corners, 9B 97 9E 9D tees, 9F cross |
| A0-A3 | round corners: down and right, down and left, up and right, up and left |
| A4 A5 | light shade, medium shade |
| A6 A7 | ball, ring |
| A8-AB | diagonal /, diagonal \, diagonal cross, dotted vertical line |
| AC-AF | triangles: lower right, lower left, upper right, upper left |
| B0-B3 | thin bar at the left, right, top, bottom edge |
| B4-B7 | arrows: up, down, left, right |
| B8-BB | heart, diamond, club, spade |
| BC-BF | block with a gap around it, hollow box, thick vertical bar, bricks |

Codes C0-FF show nothing. `TYPE`, `."` and the keyboard stay ASCII.
`TERM_GFX = 0` in `fw/term/rvpc.inc` leaves the graphics characters out
(512 bytes).

## Sound

`BEEP ( hz ms -- )` plays a tone on the buzzer, for example `440 200 BEEP`.
It returns at once and the tone ends by itself, so a program goes on while
it sounds. A new `BEEP` replaces the tone that is on; `0 0 BEEP` is silence.
The lowest pitch is 12 Hz; the buzzer is loudest near 2.7 kHz. A tone can
last up to one period longer than asked for (it ends with the pin low).

The tone comes from an interrupt of the SysTick compare register. The
pitch is exact on average. While the screen is on, each edge can be late,
because the picture comes first: by up to one scan line (28 microseconds)
in the 31-column builds, by up to two (43 microseconds) in the 23-column
builds. With `FAST` the tone is clean. In the 23-column build with the
looped pixel code, tones above about 2 kHz come out lower while the screen
is on; that build has too little time left in a scan line.

## Keys

`KEY` and `?KEY` give ASCII codes: Enter is 13, Backspace 8, Tab 9, Esc 27,
Ctrl with a letter 1 to 26. F1 to F12 give 129 to 140 (F7 gives nothing).
The cursor keys give 201 (up), 202 (left), 203 (down) and 204 (right).
Those are the codes of I, J, K and L plus 128, so `127 AND` makes these
letters of them. `EMIT` shows nothing for the codes of the cursor keys, and
the input line takes no notice of them, nor of Tab, Esc and the function
keys. Ins, Del, Home, End and the page keys give nothing.

## Words for games

- `SCR ( x y -- a )` gives the address of the screen cell in column x and
  row y. A character code stored there with `C!` shows at once, without
  moving the cursor: `166 15 9 SCR C!` puts a ball in the middle. It is
  right in the 31- and in the 23-column builds.
- `CURSOR ( f -- )` hides the cursor (`0 CURSOR`) or shows it again
  (`1 CURSOR`).
- `RND ( n -- u )` gives a random number from 0 to n - 1. It needs no seed:
  every call mixes in the free-running timer, so the numbers depend on when
  the keys were pressed. `0 RND` gives all 32 bits.

## Examples

`fw/forth/examples/` has three games, written in Forth for the 31-column
build. This Forth keeps no source text, so the files are meant to be typed
in: no line is longer than 60 characters, and each file comes in parts that
fit the RAM dictionary and end with `SAVE`. All three games need
`gamekit.fth`, which is typed in first. No word in these files takes more
than three rows of the screen when `SEE` lists it, so that a word can be
read on the board and typed in again.

| File | Start with | What it is | Left player | Right player |
| --- | --- | --- | --- | --- |
| `gamekit.fth` | | What the games share: 24 bytes of memory for the game that runs, `GKEY` to find a pressed key in a string of game keys, the scores. | | |
| `paddle.fth` | `PADDLE` | Bat and ball for two. A bat keeps moving until another of its keys is pressed. Nine points win. | W up, S down, A stop | I up, K down, J stop, or cursor up, down, left |
| `blocks.fth` | `BLOCKS` | Pieces of four cells fall into a well; a full row vanishes. For one player, with speed, pieces, rows and the best number of rows (kept until power-off) beside the well, or for two side by side: the one whose well fills up first loses. Every eight rows the pieces fall faster. Space halts the game. | A left, D right, W turn, S drop | J left, L right, I turn, K drop, or the cursor keys (up turns, down drops) |
| `trails.fth` | `TRAILS` | A duel for two. Each steers a head that never stops and leaves a trail. Who runs into the wall or a trail loses the round; both in the same step is a draw. The heads get faster during a round. Five rounds win. | W up, A left, S down, D right | I up, J left, K down, L right, or the cursor keys |

`BLOCKS` first shows the keys and asks for one or two players; one player
alone may use either set of keys. Esc ends every game.

In flash, `gamekit.fth` takes 420 bytes and 28 bytes of data space,
`paddle.fth` 1,024 and 16, `blocks.fth` 2,400 and 16, `trails.fth` 816 and
none. Each file begins with a `MARKER`, whose part of the flash starts on a
new page of 64 bytes: that can cost up to 60 bytes more. A flash without
saved words has room for 3,832 bytes. `gamekit.fth`, `blocks.fth` and
`trails.fth` fit together (136 bytes of flash are left, and 68 of the
112 bytes of data space); so do `gamekit.fth`, `paddle.fth` and
`trails.fth`. `paddle.fth` and `blocks.fth` do not fit together any more.
`NOKIT`, `NOPADDLE`, `NOBLOCKS` and `NOTRAILS` remove the files again (they
are `MARKER` words: each also removes what was typed in after it).

`make -C fw/forth games` makes `fw/forth/build/31-looped/forth-16k-games.bin`
and `.elf`: the 16 KB image with `gamekit.fth`, `blocks.fth` and
`trails.fth` already saved in it. `make -C fw/forth games GAMES="paddle
trails"` puts other games in. The simulator types the files in for that;
the kernel part is the same as in `forth-16k.bin`.

### Scratch memory for a program

After `SAVE` the RAM dictionary is empty, and a running program may borrow
it: `CP @` is its first free byte, and the kernel does not touch anything
from there to the call table at its top unless something is compiled. The
RAM dictionary is 576 bytes from `$200003E8` (768 from `$20000318` in the
23-column builds); the call table takes 2 bytes for every colon word of
yours and 2 more, so with 30 colon words saved 514 bytes are free. Number
output, `WORDS`, `SEE`, `LIST` and error messages leave the area alone.
Fetch `CP @` when the program starts rather than keeping an address: then
words that are not saved yet are not overwritten. The contents are lost
with the next definition (also with `."` or `$"` typed outside a
definition, which compile), and with `EMPTY` and `SAVE`.

## Machine code

`CODE name` starts a word whose body is machine code, and `END-CODE` ends
it with the jump to the next word. There is no assembler: the opcodes are
laid down as numbers, 16-bit ones with `H,` and 32-bit ones with `,`.

    CODE BITS ( u -- n )   \ count the 1 bits
    $85A2 H,               \    mv   x11, x8
    $4401 H,               \    li   x8, 0
    $C591 H,               \ 1: beqz x11, 2f
    $0015F613 ,            \    andi x12, x11, 1
    $9432 H,               \    add  x8, x8, x12
    $8185 H,               \    srli x11, x11, 1
    $BFDD H,               \    j    1b
    END-CODE               \ 2:
    255 BITS .             \ prints 8

The registers:

| Register | Use |
| --- | --- |
| x8 | top of the data stack |
| x9 | data stack pointer; the second number is at 0(x9), the stack grows down by 4 |
| x2 (sp) | return stack pointer |
| x10 | instruction pointer of the Forth |
| x3, x4, x5, x7 | addresses that the kernel needs: must not change |
| x11 to x15, x1, x6 | free to use |

`SAVE` moves the word to flash as it is, so the code must work at any
address: relative branches only, no absolute addresses of its own. To get
opcodes from a cross-assembler, put the instructions in a file `t.s` and
run `riscv64-linux-gnu-gcc -c -march=rv32ec_zicsr -mabi=ilp32e t.s -o t.o`
and `riscv64-linux-gnu-objdump -d -M numeric t.o`. An input line holds 64
characters; a `CODE` word may go on over several lines. `SEE` shows such a
word as it can be typed in again: `CODE name`, the opcodes as numbers with
`H,` (a 32-bit opcode as two of them), and `END-CODE`. A table made with
`ICREATE` is shown the same way.

## Recursion

`RECURSE` inside a definition calls the word that is being defined:

    : FACT ( n -- n! ) DUP 1 > IF DUP 1- RECURSE * THEN ;
    10 FACT .              \ prints 3628800

(The name itself still means the older word of that name, if there is one,
until the definition is finished.) Nothing checks the depth. Each level
takes 4 bytes of the 192-byte return stack, which also has to hold the
interrupts' registers; what does not fit runs into the data stack, which
has 24 cells. In the simulator a word typed at the prompt went 35 levels
deep, and 25 levels while a `BEEP` tone was on; at 39 and at 29 levels the
oldest numbers on the data stack were damaged. Plan for 30 and 20, and for
less inside `DO` loops.

## Inner words by address

Many inner words of the kernel have no name in the dictionary, to save
flash (`NUMBER?`, `TOKEN`, the run time parts of the compiler, ...). They
can still be used by address: a number with `&` in front of it stands for
the word at that address. Typed at the prompt, `5 &$1496 .` runs the word
(`2+` in the default build as it is now; `5 $1496 EXECUTE .` does the
same). Inside a definition, `: T &$1496 ;` compiles a call to it, in the
two bytes any other word takes. `COMPILE, ( xt -- )` is there too, as in
the standard: `[ ' DUP COMPILE, ]`. `SEE` shows a word without a name in
the same form, `&$1496`, so its output can be typed in again.

The addresses are in `fw/forth/build/31-looped/helpers.txt` (one file for
each of the four builds, written by the build). They change with every
kernel build and differ between the four builds. Not every inner word can
be called on its own: some take data from the definition that calls them
or work on the return stack. Nothing checks the address, and a wrong one
crashes the machine. `&` is meant for words in flash; a call that was
compiled to a saved word by its address goes wrong when that word is
removed later (`MARKER`, `FACTORY-RESET`).

## Building

Needs GNU binutils and gcc for RISC-V (the Debian/Ubuntu package
`gcc-riscv64-linux-gnu` is enough; the Makefiles pass `-march=rv32ec_zicsr`),
`make`, a C compiler for the simulator and Python 3 for the tests. Another
toolchain: `make CROSS=riscv-none-elf-`.

    make -C emu                 # the simulator
    make -C fw/forth            # the Forth, default build
    make -C fw/forth all4       # 31/23 columns x looped/unrolled pixel code
    make -C fw/forth test       # runs the Forth in the simulator
    make -C fw/forth games      # the image with two example games in it

The outputs are in `fw/forth/build/31-looped/`:

- `forth-16k.bin` / `forth-16k.elf`: the whole 16 KB flash. **Use this
  one**: saved words of an older kernel do not fit a new kernel, so the
  rest of the flash has to be blank.
- `forth.bin` / `forth.elf`: the kernel alone.
- `helpers.txt`: the addresses of the inner words without a name.
- `forth-16k-games.bin` / `.elf` (after `make games`): the whole flash with
  example games saved in it.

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
| `fw/term/` | Console drivers in assembly: VGA text video, PS/2 keyboard, terminal, buzzer. Also builds as a stand-alone terminal test (`make -C fw/term`). |
| `fw/forth/` | The Forth: `forth.S` (modified RV003eForth) and `main.S` (memory map). `examples/` has the three games and the words they share. |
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
