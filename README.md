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

The graphics characters, the characters of your own (`GLYPH!`), `BEEP`,
the cursor keys, the example games and the
words described under "Words for games", "Machine code", "Recursion" and
"Inner words by address" were added after that run, and so were `LIST`, the
replacing of a word by typing it in again ("Changing a program"), the
new way of taking flash back, and `TITLE` with the name in the flash ("What
the image is called"). They have been tested in the simulator only,
not yet on hardware.

## What you get

- 31 x 18 characters at 56 Hz (default) or 23 x 18 at 75 Hz, 8 x 8 font.
- **New words go to RAM first.** Flash is written only when you say so:
  - `SAVE` appends all pending definitions to flash (no page erase).
  - `EMPTY` throws the pending definitions away.
  - `MARKER name` makes a word that forgets itself and everything saved
    after it. (What is saved from a marker on begins a new 64-byte page of
    the flash; up to 60 bytes are given up for that.)
  - `FACTORY-RESET` removes all saved words, the name and the shapes of
    your own characters.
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
- Graphics characters: the 16 quarter blocks (codes 128 to 143) and 16
  characters of your own (144 to 159), whose shapes `GLYPH!` writes to
  flash and `GLYPH@` reads. `BEEP` for the buzzer,
  key codes for the cursor keys, and `SCR`, `CURSOR` and `RND` for games;
  see below.
- `CODE` ... `END-CODE` for words in machine code, `RECURSE`, and `&$1234`
  to call a kernel word that has no name by its address; see below.
- `FAST` turns the screen off and gives the program the whole CPU; `SLOW`
  turns it back on. With the screen on, about a tenth of the CPU is left
  for Forth.
- Turnkey: `' word APP!` runs a saved word at power-on; Esc within the first
  second skips it.
- `TITLE name` writes a name for the saved program into the flash. A
  programmer that reads the chip can show it, with a version that counts
  the `SAVE`s; see "What the image is called".

Default build (31 columns): 12,608 bytes of the 16,384 are the kernel (128
of them the shapes of your own characters), 16
hold the name of the program, 3,760 are
free for saved words (2,288 with the unrolled pixel code; 3,504 and 2,800 in
the 23-column builds). RAM dictionary for unsaved words: 576 bytes, less 2
bytes for every colon word of your own, saved or not (768 in the 23-column
builds). An input line holds 64 characters. The kernel has 174 words with a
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
   the listing waits, with an arrow down (character 127) at the start of
   the bottom line;
   a key goes on, Esc ends it. `SEE name` shows one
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
    : SERVE 30 BX ! 13 RND 2* 6 + BY ! 2 RND 2* 1- DY ! 30 T ! ;  ok
    : SERVE 30 BX ! 4 BY ! 1 DY ! 30 T ! ; change SERVE ok
    PADDLE             \ the ball now always starts at the top (Esc ends the game)
    LIST
    : SERVE 30 BX ! 4 BY ! 1 DY ! 30 T ! ;  ok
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
memory. The kernel has only the quarter blocks, to leave the flash to your
words; a program gives up to 16 more characters the shapes it needs. The
shapes in the kernel were drawn for this project (`fw/term/tools/mkgfx.py`
generates `fw/term/gfx.inc`, and has the shapes of the example games).

| Codes | Hex | Shapes |
| --- | --- | --- |
| 127 | 7F | arrow down. `LIST`, `SEE` and `WORDS` show it when they wait |
| 128-143 | 80-8F | quarter blocks: 128 + 1 (upper left) + 2 (upper right) + 4 (lower left) + 8 (lower right). 128 is empty, 143 is full |
| 144-159 | 90-9F | your own characters: the shapes that `GLYPH!` gave them. One that has no shape yet shows as a full block |

`EMIT` shows nothing for the codes 160-255 (the cursor keys have codes
there); stored in the screen memory, these show garbage. `TYPE`, `."` and
the keyboard stay ASCII.

### Characters of your own

`GLYPH! ( r0 r1 r2 r3 r4 r5 r6 r7 c -- )` gives character c, 144 to 159, a
shape: eight rows of eight pixels, the top row first. A row is a number in
which bit 7 (128) is the leftmost pixel and bit 0 the rightmost, so in
binary it reads like the picture:

    BINARY
    01100110
    11111111
    11111111
    11111111
    01111110
    00111100
    00011000
    00000000
    DECIMAL 144 GLYPH!
    144 EMIT

This makes character 144 a heart and shows it. Only the low 8 bits of a row
count. A code that is not 144 to 159 gives the error `glyph?`, and nothing
is written.

`GLYPH@ ( c -- r0 r1 r2 r3 r4 r5 r6 r7 )` reads a shape back in the same
form. After the lines above, `144 GLYPH@ .S` shows
`102 255 255 255 126 60 24 0` (and `2DROP 2DROP 2DROP 2DROP` takes the
numbers off the stack again). It reads every character that has a shape,
32 to 159: `65 GLYPH@ 145 GLYPH!` makes 145 a copy of the letter A, to
start a new shape from. Other codes give `glyph?`.

What to know about them:

- The shapes are in flash, in two pages of their own (8 characters each),
  not in the dictionary: they cost no room for words. `GLYPH!` writes at
  once, and the screen goes dark for a moment as it does for `SAVE`. The
  same shape again writes nothing. A new shape for a character that has
  one erases and rewrites the page, with the other seven characters in it
  as they were.
- `GLYPH!` is typed as a command, outside colon definitions (the example
  games have such lines at the top). Inside a word it works too:
  `paddle.fth` makes its 16 dots in a loop.
- `cave.fth` is the example to read for making shapes from pictures. Its
  bat is typed in as two pictures in binary, as the heart above. Two short
  words then read a picture back with `GLYPH@` and make five more
  characters of it: the same picture 2, 4 and 6 pixel rows further down,
  and for 4 and 6 rows the part that reaches into the cell below. With
  these the bat moves in steps of a quarter of a row.
- The shapes stay through power-off, `SAVE`, `EMPTY` and the `MARKER`
  words: forgetting a program does not take its shapes back. Only
  `FACTORY-RESET` erases them (to full blocks again).
- There is one set of 16 for the whole flash, so the shapes of one program
  at a time. `paddle.fth` makes round dots of all 16. `cave.fth` takes
  all 16 too: twelve for its bat and four for the ends of its rock.
  `blocks.fth` and
  `trails.fth` share two (144 block, 145 box) and have 146-151 (lines and
  corners) and 152-154 (ball, ring, cross) for themselves, so these two
  can be in the flash together. An image with `paddle.fth` and an image
  with `blocks.fth` and `trails.fth` use the same characters for different
  shapes: a game typed in later changes the shapes of the one before.
- A changed shape changes the CRC of the image, while its name and version
  stay the same (see "What the image is called").

`TERM_GFX = 0` in `fw/term/rvpc.inc` leaves the graphics characters 128 to
159 out (256 bytes of shapes), and with them `GLYPH!` and `GLYPH@`. The
Forth builds that way; it was not tested.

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
  moving the cursor: `143 15 9 SCR C!` puts a full block in the middle. It is
  right in the 31- and in the 23-column builds.
- `CURSOR ( f -- )` hides the cursor (`0 CURSOR`) or shows it again
  (`1 CURSOR`).
- `RND ( n -- u )` gives a random number from 0 to n - 1. It needs no seed:
  every call mixes in the free-running timer, so the numbers depend on when
  the keys were pressed. `0 RND` gives all 32 bits.

## Examples

`fw/forth/examples/` has four games, written in Forth for the 31-column
build. Each makes the shapes it draws with at its top, with `GLYPH!` (see
"Characters of your own"). This Forth keeps no source text, so the files are meant to be typed
in: no line is longer than 60 characters, and each file comes in parts that
fit the RAM dictionary and end with `SAVE`. All four games need
`gamekit.fth`, which is typed in first. No word in these files takes more
than three rows of the screen when `SEE` lists it, so that a word can be
read on the board and typed in again.

| File | Start with | What it is | Left player | Right player |
| --- | --- | --- | --- | --- |
| `gamekit.fth` | | What the games share: 24 bytes of memory for the game that runs, `GKEY` to find a pressed key in a string of game keys, the scores. | | |
| `paddle.fth` | `PADDLE` | Bat and ball for two, drawn with quarter-block points (62 x 36 of them), so the ball, a round dot, and the bats move in steps of half a character. One press of a key moves a bat one row. A bat sends the ball back as a wall would; a ball that comes from outside onto an end of a bat (its end point or the corner next to it) goes back the way it came; a ball that passes above or below a bat flies on to the edge of the screen, and the other player has a point. Nine points win. | W up, S down | I up, K down, or cursor up, down |
| `blocks.fth` | `BLOCKS` | Pieces of four cells fall into a well; a full row vanishes. For one player, with speed, pieces, rows and the best number of rows (kept until power-off) beside the well, or for two side by side: the one whose well fills up first loses. Every eight rows the pieces fall faster. Space halts the game. | A left, D right, W turn, S drop | J left, L right, I turn, K drop, or the cursor keys (up turns, down drops) |
| `trails.fth` | `TRAILS` | A duel for two. Each steers a head that never stops and leaves a trail. Who runs into the wall or a trail loses the round; both in the same step is a draw. The heads get faster during a round. Five rounds win. | W up, A left, S down, D right | I up, J left, K down, L right, or the cursor keys |
| `cave.fth` | `CAVE` | A game for one, with one key. A bat flies through a cave that comes from the right. The bat falls all the time; a key makes it flap its wings once, which lifts it a little more than a row. Every ninth column of the cave is rock, with a gap of five rows: each one that the bat gets past is a point. Touching rock, roof or floor ends the flight; then any key starts a new one. The top row has the points and the best flight since power-on. The bat is drawn with 12 characters of the game's own, so it moves in steps of a quarter of a row and flaps. | Space, W or cursor up: a beat of the wings | |

`BLOCKS` first shows the keys and asks for one or two players; one player
alone may use either set of keys. Esc ends every game.

A tick of `CAVE` is 50 ms of waiting and the work, which took 1 ms in the
simulator, and 4 ms on every second tick, when the cave moves a column: a
column in 107 ms, rock about once a second. The bat falls a row in four
ticks at most. It runs on the board; `cave.fth` says in its comments which
numbers make it easier or harder.

In flash, `gamekit.fth` takes 420 bytes and 28 bytes of data space,
`paddle.fth` 1,240 and 16, `blocks.fth` 2,400 and 16, `trails.fth` 816 and
none, `cave.fth` 1,328 and 16. Each file begins with a `MARKER`, whose part of the flash starts on a
new page of 64 bytes: that can cost up to 60 bytes more. The shapes take
none of this room. A flash without
saved words has room for 3,752 bytes; when the first thing saved is a
`MARKER`, as here, 48 of them are not used (see "What the image is
called"). `gamekit.fth`, `blocks.fth` and
`trails.fth` fit together (8 bytes of flash are left, and 68 of the
112 bytes of data space). `gamekit.fth`, `paddle.fth` and
`trails.fth` have room together too, but `trails.fth` gives five of the
round dots of `paddle.fth` other shapes.
`paddle.fth` and `blocks.fth` do not fit together any more.
`cave.fth` gives all 16 characters shapes of its own: saved together with
another game, only the one that was typed in last looks right
(`gamekit.fth`, `paddle.fth` and `cave.fth` leave 648 bytes of flash
free).
`NOKIT`, `NOPADDLE`, `NOBLOCKS`, `NOTRAILS` and `NOCAVE` remove the files
again (they
are `MARKER` words: each also removes what was typed in after it).

`make -C fw/forth games` makes `fw/forth/build/31-looped/forth-16k-games.bin`
and `.elf`: the 16 KB image with `gamekit.fth` and `paddle.fth` already
saved in it. `make -C fw/forth games GAMES="blocks trails"` puts other
games in. The simulator types the files in for that;
the kernel part is the same as in `forth-16k.bin`, but for the shapes of
the games' characters. With `paddle.fth` alone,
2,016 bytes of flash and 68 of data space stay free for words of your own;
with `cave.fth` alone (`GAMES="cave"`) 1,928 and 68.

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
the word at that address. Typed at the prompt, `5 &$0F8E .` runs the word
(`2+` in the default build as it is now; `5 $0F8E EXECUTE .` does the
same). Inside a definition, `: T &$0F8E ;` compiles a call to it, in the
two bytes any other word takes. `COMPILE, ( xt -- )` is there too, as in
the standard: `[ ' DUP COMPILE, ]`. `SEE` shows a word without a name in
the same form (`&$F8E`, without the zero in front), so its output can be
typed in again.

The addresses are in `fw/forth/build/31-looped/helpers.txt` (one file for
each of the four builds, written by the build). They change with every
kernel build and differ between the four builds. Not every inner word can
be called on its own: some take data from the definition that calls them
or work on the return stack. Nothing checks the address, and a wrong one
crashes the machine. `&` is meant for words in flash; a call that was
compiled to a saved word by its address goes wrong when that word is
removed later (`MARKER`, `FACTORY-RESET`).

## What the image is called

The flash carries a name and a version of the program that is saved in it,
so that a programmer which reads a chip can say what it holds and file a
backup under that name. This is the format (all addresses are flash
addresses, cells are 16 bits, low byte first):

- The kernel ends at an address A that is a multiple of 64 (`CTOP` in the
  sources; it is different in every build).
- A-4 to A-1: the four ASCII bytes `RVF1`, the last bytes of the kernel.
- A to A+15: the name, 1 to 16 printable ASCII characters (0x21 to 0x7E),
  the rest 0xFF. All 0xFF, erased flash, means no name.
- From A+16: the chain of saved blocks. Every `SAVE` and every `APP!`
  appends one block.

To find A, try 64, 128, 192, ...: the mark must be at A-4, and the cell at
A+16 must be one that a chain can begin with: 0xFFFF, 0, or the "next" of
a block as below.

The version is the number of blocks in the chain. It is not stored; walk
the chain as the kernel does at every start:

1. x = A+16.
2. If x is 0x4000, the end of the flash, the chain ends. Else read the
   cell n at x.
3. n = 0 is a seal (the rest of this page is not used): x becomes the next
   multiple of 64 above x, the version stays; go to 2.
4. If n > x, n <= 0x4000 and n is a multiple of 4, this is a block that
   counts: the version is one more, x becomes n; go to 2.
5. Anything else (0xFFFF is erased flash) ends the chain.

So a kernel alone has version 0, and every `SAVE` and `APP!` makes the
version one more. A `MARKER` word that forgets saved words takes their
blocks away, and the version goes back by as many. Two chips can therefore
have the same name and version and still differ; the CRC-32 of the whole
16 KB tells them apart. (The shapes of your own characters, `GLYPH!`, are
in the kernel's part, in the 128 bytes from A-256 on. They are in the CRC,
but a new shape changes neither name nor version.)

`TITLE name` writes the name: the next word of the line, as it was typed
(upper and lower case are kept), cut to 16 characters. It is written to
flash at once, before or after a `SAVE`; the screen goes dark for a moment
as it does for `SAVE`. A name can be given once. If there is one, `TITLE`
shows it and writes nothing:

    TITLE PADDLE  ok
    TITLE BAT+BALL PADDLE is set

`TITLE` alone shows the name the same way; if there is none, it does
nothing. `FACTORY-RESET` erases the name together with all saved words,
and nothing else does: `EMPTY` and the `MARKER` words leave it. (If a
`MARKER` is the first thing that is saved, as in `gamekit.fth`, its part of
the flash begins on the page behind the name, and the 48 bytes between are
not used.)

`python3 fw/forth/tools/imageid.py FILE.bin` reads all this out of an image
file: the CRC-32 (the one of zlib, over the file padded with 0xFF to 16,384
bytes), the name and the version, or that the file is not an image of this
Forth. It is the reference for the rules above.

    $ cd fw/forth
    $ python3 tools/imageid.py build/31-looped/forth-16k.bin build/31-looped/forth-16k-games.bin
    build/31-looped/forth-16k.bin: CRC 3B1A2EDC, no name, version 0 (kernel to 0x3140)
    build/31-looped/forth-16k-games.bin: CRC 435A8B57, name PADDLE, version 4 (kernel to 0x3140)

`make games` types `TITLE` too: the image with `paddle.fth` is called
`PADDLE`, the one of `GAMES="blocks trails"` is `BLOCKS+TRAILS` (the names
of the games joined with `+`, cut to 16 characters), the one of
`GAMES="cave"` is `CAVE`. `forth-16k.bin` has no
name.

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
  example games saved in it, and their name.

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
| `fw/forth/` | The Forth: `forth.S` (modified RV003eForth) and `main.S` (memory map). `examples/` has the four games and the words they share. |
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
