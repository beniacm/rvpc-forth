/*
 * main.S - RVPC eForth: top-level file
 *
 * A Forth for the Olimex RVPC (WCH CH32V003J4M6: RV32EC, 48 MHz, 16 KB
 * flash, 2 KB RAM) on the board's own console: PS/2 keyboard and VGA text
 * screen.  It is made of two parts, assembled as ONE unit in the order
 * below (so that calls between them get short encodings, and so that the
 * pixel code stays below address 0x800, which the line interrupt needs):
 *
 *   ../term/   the console drivers, included unchanged:
 *              startup.S (vector table, reset, clock, hardware setup),
 *              video.S, kbd.S, term.S, with rvpc.inc
 *   forth.S    the Forth kernel: RV003eForth by Wolfgang Strauss, changed
 *              to use these drivers and to compile new words into RAM
 *              (the list of changes is at the top of that file).  It
 *              includes the drivers' character shapes, font.inc and
 *              gfx.inc, near its end, where they begin a flash page.
 *
 * Copyright (C) 2026 the rvpc-forth authors
 * forth.S: Copyright (C) 2026 Wolfgang Strauss (wost), based on
 *   MSP430eForth by Dr. Chen-Hanson Ting; see that file.
 * Drivers: parts derived from the RVPC project, https://github.com/OLIMEX/RVPC,
 *   Copyright (c) 2024 Olimex Ltd, Copyright (c) 2024 Curtis Whitley;
 *   see the files in ../term.
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, version 3.
 *
 * This program is distributed in the hope that it will be useful, but
 * WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
 * General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program. If not, see <http://www.gnu.org/licenses/>.
 *
 * ----------------------------------------------------------------------
 * MEMORY MAP
 *
 * The numbers are those of the default build (31 columns, looped pixel
 * routine); "make sizes" prints them for the build at hand, taken from
 * the symbols.  Where the 23-column build differs it is noted.
 *
 * RAM, 0x20000000 .. 0x20000800 (2048 bytes)
 *
 *   address  size  what
 *   -------  ----  ------------------------------------------------------
 *   0x000     868  driver block (rvpc.inc): 2 line buffers, variables,
 *                  keyboard ring, 31 x 18 screen.      (23 columns: 660)
 *                  (GLYPH! borrows the first 64 bytes of the line buffers
 *                  while it has the screen off.)
 *   0x364      68  user area: 17 cells ('BOOT BASE tmp #TIB >IN HLD 'EVAL
 *                  CONTEXT CP DP LAST, C, accumulator, FCP FLAST FDP, the
 *                  state of RND, the end of the dictionary's room).  (The
 *                  video interrupt reads 32 bytes behind the screen
 *                  without using them: these.)
 *   0x3A8      64  terminal input buffer (TIB)
 *   0x3E8     576  RAM dictionary: new words, until SAVE or EMPTY, growing
 *                  up from 0x3E8; and the call table, growing down from
 *                  0x628: 2 bytes for every colon word of the user, in
 *                  RAM or in flash, and 2 for the next one.  See "The
 *                  call table" in forth.S.             (23 columns: 768)
 *   0x628      36  relocation map: 1 bit per 16-bit cell of the RAM
 *                  dictionary                          (23 columns: 48)
 *   0x64C     148  variable space (VARIABLE, CREATE, ALLOT), growing up
 *                  from DP.  The 36 bytes above HERE are scratch (TOKEN
 *                  puts the word it parsed there, number output is built
 *                  downwards from PAD = HERE + 36), so 112 bytes can be
 *                  allotted.                           (23 columns: 152)
 *   0x6E0      96  data stack, 24 cells, growing down from 0x740.  (The
 *                  top of stack is in a register.)
 *   0x740     192  return stack, growing down from 0x800: 24 cells for
 *                  Forth, and 2 x 48 bytes for the frames that the CPU
 *                  pushes when an interrupt is taken (two: the line
 *                  interrupt can come in the middle of the buzzer's).
 *
 *   No stack is checked for overflow.  The return stack runs into the
 *   data stack, the data stack into the scratch area and the variables.
 *   (The tests fill the RAM with a pattern and report how much of each
 *   stack was ever used: "stack marks" in tools/forthtest.py.)
 *
 * Flash, 0x0000 .. 0x4000 (16384 bytes; programmed through 0x08000000)
 *
 *   0x0000  vector table (39 entries), reset code, clock and hardware
 *           setup, video, keyboard, terminal               2656 bytes
 *           Forth kernel, all but its last two words       see "make sizes"
 *           (padding, 0 to 63 bytes, to the next page of 64 bytes)
 *   font    the character shapes, 8 bytes each: 16 pages
 *           codes 32..127, ASCII and an arrow down          768 bytes
 *           codes 128..143, quarter blocks (TERM_GFX)       128 bytes
 *           codes 144..159, the user's characters: erased   128 bytes
 *           in the image, written by GLYPH!.  They are two
 *           pages with nothing else in them.
 *           the last two words of the kernel (MOD, COLD)    124 bytes
 *           and the mark "RVF1": two pages                    4 bytes
 *   CTOP    the name of the program, written by TITLE        16 bytes
 *   +16     saved words: a chain of blocks, each written by one SAVE
 *           (8 bytes of header and the words) or by APP! (8 bytes).  The
 *           block of a MARKER begins a page (64 bytes).  See "The
 *           dictionary in flash" in forth.S.
 *   0x4000  end
 *
 * Registers (see forth.S): x3 = NEXT, x4 = DOLST, x5 = DOCON, x7 =
 * RAM_end, x8 = top of stack, x9 = data stack pointer, x10 = ip, x11..x15
 * scratch, sp = return stack; x6 is scratch (ip waits there during calls
 * to the drivers).  The interrupt handlers of the drivers use only what
 * the CPU saves for them (x1, x5-x7, x10-x15).
 * ----------------------------------------------------------------------
 */

#include "rvpc.inc"

    .option norelax

    .globl vectors, vid_line_isr, vid_pixels, vid_pixels_end, font, font_end
    .globl image_end, vid_sled, DRV_RAM_BASE, DRV_RAM_END, DRV_RAM_SIZE
    .globl clock_init, drv_init, video_on, video_off, kbd_poll, kbd_key
    .globl term_emit, term_cls, term_at, kbd_isr, vid_frame_isr, main
#if SND_BEEP
    .globl snd_isr, beep_start
#endif
    .globl CTOP, GTAIL

    .text

address0:                       /* address 0: the macro t(x) of forth.S needs it */

/* module boundaries for the size report (tools/sizes.sh) */
_m0_startup:
#include "startup.S"
    .balign 2
_m1_video:
#include "video.S"
    .balign 2
_m2_keyboard:
#include "kbd.S"
    .balign 2
_m3_terminal:
#include "term.S"
#if SND_BEEP
#include "snd.S"
#endif
    .balign 2
_m5_forth:
#include "forth.S"              /* (with font.inc and gfx.inc: font .. font_end) */
_m6_end:
image_end:
