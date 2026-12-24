/*
 * main.S - RVPC terminal proof of concept: top-level file
 *
 * A terminal-only firmware for the Olimex RVPC (CH32V003J4M6): keys typed
 * on the PS/2 keyboard appear on the VGA screen.  It is the first step
 * towards a Forth for the RVPC and contains the drivers that Forth will
 * use.  Everything is assembled as ONE unit, in the order below, so that
 * calls and branches between the modules get their short encodings.
 *
 * Copyright (C) 2026 the rvpc-forth authors
 * Parts derived from the RVPC project, https://github.com/OLIMEX/RVPC,
 *   Copyright (c) 2024 Olimex Ltd, Copyright (c) 2024 Curtis Whitley
 * (see the individual files).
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
 * DRIVER INTERFACE  (what the Forth kernel needs to know)
 *
 * Registers.  Every routine is called with "jal" (return address in ra)
 * and preserves x3, x4, x5, x8, x9 and sp.  None uses the stack.
 * "Clobbers" lists everything else a routine may change, ra apart.
 *
 *   routine     in                  out            clobbers
 *   ---------   -----------------   ------------   ----------------------
 *   clock_init  -                   -              a3 a4 a5
 *   drv_init    -                   -              a0 a1 a2 a3 a4 a5 t1
 *   video_off   -                   -              a4 a5
 *   video_on    -                   -              a4 a5
 *   kbd_poll    -                   a0 = key or 0  a1 a2 a3 a4 a5
 *   kbd_key     -                   a0 = key       a1 a2 a3 a4 a5 t1
 *   term_emit   a0 = character      -              a0 a2 a3 a4 a5
 *   term_cls    -                   -              a2 a3 a4 a5
 *   term_at     a0 = row, a1 = col  -              a5
 *   beep_start  a0 = half period,   -              a0 a1 a2 a3 a4 a5
 *               a1 = length (snd.S)
 *
 * Interrupts.  Four handlers, to be entered in the vector table:
 *   vector 12 (SysTick)  snd_isr         an edge of a buzzer tone (only
 *                                        while a tone is on)
 *   vector 20 (EXTI7_0)  kbd_isr         PS/2 clock, only between video_off
 *                                        and video_on
 *   vector 35 (TIM1 UP)  vid_frame_isr   once per frame
 *   vector 38 (TIM2)     vid_line_isr    once per scan line; with the
 *                                        screen on it also receives the
 *                                        PS/2 bits
 * They need the hardware prologue/epilogue and interrupt nesting
 * (INTSYSCR = 3) and use only x1, x5-x7, x10-x15.  The other three
 * interrupt the buzzer's handler, nothing else nests: 2 x 48 bytes of
 * whatever stack is current.  With the screen on,
 * the line interrupt takes 88 to 92 % of the CPU (video_off: all of it
 * goes to the foreground, the monitor stays in sync on a black picture).
 * The foreground must not keep interrupts disabled for more than a few
 * cycles while the screen is on: a line interrupt that starts late draws
 * its line late.  While the CPU is held up by a flash write or erase
 * (about 3 ms), scan lines stay black and PS/2 bits are lost.
 *
 * RAM.  One block, DRV_RAM_BASE .. DRV_RAM_END (rvpc.inc, section 4):
 *   vid_frames  word   frame counter (a time base: 56 or 75 per second)
 *   vid_blink   byte   cursor blink mask; 0 hides the cursor
 *   term_row, term_col  bytes, read only (set them with term_at)
 *   vid_screen  VID_ROWS x VID_COLS bytes; may be read and written freely
 *               (character codes: 0x20..0x7F font.inc, 0x80..0x9F gfx.inc)
 *   vid_line    the line buffers.  Between video_off and video_on nobody
 *               uses them: the first 64 bytes may be borrowed then (the
 *               Forth's GLYPH! does that)
 *
 * Other resources taken: TIM1, TIM2, EXTI line 1, pins PA1 PA2 PC1 PC2
 * PC4 PD1, the AFIO remap register.  SysTick: beep_start starts it as a
 * free running counter at HCLK / 8 and uses its compare register and
 * interrupt; STK_CNT may be read by anyone, written by no one.
 *
 * Options (rvpc.inc, section 1): TERM_GFX = 0 leaves out the graphics
 * glyphs, SND_BEEP = 0 the buzzer.
 *
 * Character shapes: font.inc and gfx.inc are one table of 8 bytes for
 * each code from 0x20 on, which the line interrupt reads.  Its last 128
 * bytes (codes 0x90..0x9F) are erased flash, for characters that a
 * program defines.  Nothing here writes them.  (The Forth does: it places
 * the table so that those bytes are two flash pages of their own.)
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

    .text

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
_m4_font:
font:
    .include "font.inc"
#if TERM_GFX
    .include "gfx.inc"          /* codes 0x80..0x9F: must follow font.inc */
#endif
font_end:
    .balign 2
_m5_demo:
#include "demo.S"
    .balign 4
_m6_end:
image_end:
