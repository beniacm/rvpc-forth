/*
 * video.S - VGA text video for the Olimex RVPC: line interrupt, frame
 *           interrupt, video_on / video_off
 *
 * Copyright (C) 2026 the rvpc-forth authors
 *
 * Derived from vga.c of the RVPC project, https://github.com/OLIMEX/RVPC
 *   Copyright (c) 2024 Olimex Ltd
 *   Copyright (c) 2024 Curtis Whitley
 * (sync generation by TIM2/TIM1, line numbering, and the per-pixel
 * instruction sequence "and / sw / srli" writing to GPIOC_BSHR), and from
 * the 8-bit font expansion of the RVPC_TinyBasic variant of the same code.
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
 * HOW IT WORKS
 *
 * TIM2 makes HSync by PWM on PC1 and interrupts at the start of every
 * sync pulse.  TIM1 counts TIM2's periods (so TIM1_CNT is the number of
 * the current scan line, 0..625) and makes VSync by PWM on PA1.  All of
 * that is hardware and keeps running whatever the software does.
 *
 * Every glyph row is shown on 4 scan lines.  The pixels of a scan line
 * come from a "line buffer" of one word per character cell:
 *
 *      bits 2..9     the 8 pixels, leftmost in bit 2
 *      bits 18..25   the same 8 pixels, inverted
 *
 * For every pixel the interrupt writes (word AND 0x00040004) to
 * GPIOC_BSHR and shifts the word right: BS2 is set for a lit pixel, BR2
 * for a dark one, never both, and no other port C pin is touched.  This
 * is Olimex's pixel code and word format (WRITE_GLYPH_LINE in vga.c).
 *
 * There are TWO line buffers.  While the 4 scan lines of glyph row L are
 * being drawn from one of them, the other is filled with glyph row L+1,
 * a quarter of the columns on each of the 4 scan lines.  This work is
 * done BEFORE the pixels of the scan line, in the time between HSync and
 * the left edge of the picture, where Olimex's code sits in a delay
 * loop; nothing is left to do after the last pixel.  (Olimex expand a
 * whole text line after the pixels of every 4th scan line; that takes
 * longer than a line, the next line interrupt is lost and that scan line
 * stays black.  Here every scan line is drawn.)
 *
 * The left edge is placed by the timer, not by counting instructions:
 * TIM2 runs unprescaled, so TIM2_CNT is the number of CPU cycles since
 * the start of HSync.  When its work is done the handler polls the
 * counter until it has reached VID_HPOS, then jumps into a row of 16
 * one-cycle "nop"s, the further in the later it is, so that the first
 * pixel leaves a fixed number of cycles after VID_HPOS on every line.
 * This takes out the interrupt latency (0..5 cycles, depending on the
 * instruction that was interrupted), which would otherwise make the
 * columns ragged by up to a pixel, and it takes out anything else that
 * makes the handler's work longer on one line than on another - the
 * cursor, a keyboard clock edge - as long as the work is done by
 * VID_HPOS + 15.  A line that is later than that is drawn 16 cycles to
 * the right.
 *
 * Nothing else interrupts while the screen is on: the keyboard clock is
 * looked at once per scan line, first thing in this handler (KBDEDGE in
 * rvpc.inc, described in kbd.S).  The time that takes, 10 to 34 cycles,
 * comes out of the wait for VID_HPOS, so the keyboard never moves a
 * pixel.
 *
 * The update flag is cleared first thing.  Should a handler ever end
 * after the next line has begun, that line's request is pending and is
 * served at once: the line is drawn late (shifted right) if the delay is
 * more than the wait before the pixels can absorb, but never lost.
 *
 * Scan line numbering:  v = TIM1_CNT - (VID_VTOP - 4), 0..579 is "ours":
 *      Lp = v >> 2          glyph line being expanded now, 0..144
 *      k  = v & 3           which quarter of its columns
 *      v >> 5               text row of Lp;  (v >> 2) & 7 glyph row of Lp
 *      v >= 4               pixels are drawn, of glyph line Lp - 1
 * Glyph line Lp lives in buffer number (Lp & 1).  v = 0..3 are the last
 * 4 dark lines above the picture; v = 576..579 expand a glyph line 144
 * that does not exist and is never shown: they read the 32 bytes after
 * the screen.  With 31 columns the 4 quarters are 32 characters; the
 * 32nd is the first of the next row and goes into a 32nd buffer word
 * that is never drawn (23 columns: 24).
 *
 * Interrupt handlers use only x1, x5-x7 and x10-x15, which the hardware
 * prologue/epilogue (HPE, INTSYSCR bit 0) saves and restores on the
 * interrupted program's stack (48 bytes).  They use no other stack and
 * neither gp nor tp.
 * ----------------------------------------------------------------------
 */

/* One character cell, exactly as WRITE_GLYPH_LINE in Olimex's vga.c:
 * 64 bytes.                                                             */
    .macro PIXCELL offset
    lw    a3, \offset(a2)       /* glyph row of this cell                */
    .rept 7
    and   a4, a3, t0            /* BS2 if the pixel is lit, else BR2     */
    sw    a4, 0(a1)             /* to GPIOC_BSHR                         */
    srli  a3, a3, 1             /* next pixel into bits 2 and 18         */
    .endr
    and   a4, a3, t0
    sw    a4, 0(a1)
    .endm

/* One character of the text into the line buffer.
 * t2 -> characters, a3 -> font (see below), a4 = VID_PIX_INV, a2 -> words */
    .macro EXPAND i
    lbu   a5, (V(vid_screen) + \i)(t2)  /* character                             */
    slli  a5, a5, 3
    add   a5, a5, a3
    lbu   a5, %lo(font - 8 * 0x20)(a5)  /* its 8 pixels, leftmost in bit 0       */
    slli  a5, a5, 2                     /* ... in bit 2: the BS bits             */
    slli  a0, a5, 16
    or    a5, a5, a0                    /* a copy in bits 18..25                 */
    xor   a5, a5, a4                    /* inverted: the BR bits                 */
    sw    a5, (4 * \i)(a2)
    .endm

/* Wait for the left edge of the picture, then go and draw (or return, on
 * the 4 lines above the picture).  t1 = v, ra = TIM2_BASE.               */
    .macro VIDWAIT
    li    a5, 4
    bltu  t1, a5, vid_ret               /* v = 0..3: above the picture           */
1:  lhu   a4, TIM_CNT(ra)               /* cycles since the start of HSync       */
    addi  a4, a4, -VID_HPOS
    bltz  a4, 1b                        /* wait for VID_HPOS (11 cycles a turn)  */
    andi  a4, a4, 15                    /* 0..10 cycles past it, or up to 15 if  */
    slli  a4, a4, 1                     /* the work took that long: skip one     */
    jalr  zero, %lo(vid_sled)(a4)       /* "nop" per cycle                       */
    .endm

/* ----------------------------------------------------------------------
 * vid_line_isr - TIM2 update interrupt, once per scan line (vector 38)
 * ---------------------------------------------------------------------- */
    .balign 4
vid_line_isr:
    lui   ra, %hi(TIM2_BASE)            /* ra is just a register here            */
    sh    zero, TIM_INTFR(ra)           /* acknowledge                           */
    lui   t0, %hi(RAM_ORG)              /* t0 = base for all RAM accesses        */
    KBDEDGE vid_kbd_done                /* PS/2 clock edge since the last line?  */
vid_kbd_done:
    lui   a5, %hi(TIM1_CNT)
    lhu   t1, %lo(TIM1_CNT)(a5)         /* number of this scan line, 0..625      */
    addi  t1, t1, -(VID_VTOP - 4)       /* t1 = v                                */
    li    a5, VID_VLINES + 4
    bgeu  t1, a5, vid_ret               /* a blanked line: nothing to do         */

    /* --- expand VID_CHUNK characters of glyph line Lp ---------------- */
    srli  a0, t1, 5                     /* text row of Lp, 0..18                 */
    MULCOLS a5, a0                      /* a5 = row * VID_COLS                   */
    andi  a2, t1, 3                     /* k = quarter, 0..3                     */
    MULCHUNK a2, a0                     /* a2 = first column of the quarter      */
    add   t2, a5, a2
    add   t2, t2, t0                    /* t2 -> characters   (less vid_screen)  */
    BUFOFFS a1, t1
    .if V(vid_line) != 0
    addi  a1, a1, V(vid_line)
    .endif
    add   a1, a1, t0                    /* a1 -> line buffer number Lp & 1       */
    slli  a2, a2, 2
    add   a2, a2, a1                    /* a2 -> the words to fill               */
    srli  a3, t1, 2
    andi  a3, a3, 7                     /* glyph row 0..7                        */
    lui   a5, %hi(font - 8 * 0x20)
    add   a3, a3, a5                    /* a3 + 8 * character + %lo -> font byte */
    lui   a4, %hi(VID_PIX_INV)
    .set  vid_i, 0
    .rept VID_CHUNK - 1                 /* no loop: 9 instructions per character */
    EXPAND vid_i
    .set  vid_i, vid_i + 1
    .endr
    /* The 4 quarters are one character more than a text row has: the
     * last one of the last quarter is never shown.  Where the cursor is,
     * its time is used to invert the cursor's cell instead.  vid_ckey
     * holds (row << 5) | VID_CKEY_LOW, or 0xFFFF, set once per frame: it
     * equals v (but for the masked bits) on the scan lines that complete
     * a glyph line of the cursor's text row.                             */
    lhu   a5, V(vid_ckey)(t0)
    xor   a5, a5, t1
    andi  a5, a5, VID_CKEY_MASK
    beqz  a5, vid_cursor
    EXPAND vid_i
    VIDWAIT

vid_cursor:
    lbu   a5, V(vid_cpos)(t0)           /* 4 * column                            */
    add   a5, a5, a1
    lw    a3, 0(a5)
    addi  a4, a4, VID_PIX_XOR - VID_PIX_INV
    xor   a3, a3, a4
    sw    a3, 0(a5)
    VIDWAIT                             /* (a copy: saves a jump)                */

    .balign 4
vid_sled:
    .rept 16
    nop                                 /* 2-byte instructions, 1 cycle each     */
    .endr
vid_sled_end:
    .if vid_sled_end - vid_sled != 32
    .error "the nops of vid_sled must be 2-byte instructions"
    .endif

    /* --- pixels of glyph line Lp - 1, from the other buffer -----------
     * (From here on every line takes the same path: what is set up here
     * rather than before the wait costs no time.)                        */
    xori  a2, a1, VID_LB_STRIDE         /* a2 -> line buffer to show             */
    lui   a1, %hi(GPIOC_BASE)
    addi  a1, a1, GPIO_BSHR
    li    t0, VID_PIX_SET
#if VID_UNROLLED
    /* Olimex's routine: one copy per column, 64 bytes each.             */
    .balign 4                           /* (a "nop" here is run on every line)   */
vid_pixels:
    .set  vid_i, 0
    .rept VID_COLS
    PIXCELL (4*vid_i)
    .set  vid_i, vid_i + 1
    .endr
#else
    /* The same cells, VID_LOOP_CELLS of them, in a loop.  The loop is
     * entered at its cell number VID_LOOP_SKIP, so that the last turn
     * ends with the last column; to need no jump for that, the cells
     * before the entry point are placed after the others:
     *
     *      vid_pixels: cells SKIP .. CELLS-1
     *                  beqz  (leave after the last column)
     *                  cells 0 .. SKIP-1
     *                  addi; addi; j vid_pixels
     *
     * These lengthen the pixel before them, the 8th of a cell - in most
     * glyphs the blank gap between two characters.                       */
    li    a0, (VID_COLS - VID_LOOP_FIRST) / VID_LOOP_CELLS  /* turns after the first */
    li    a5, 4                         /* for the end of the line               */
    .balign 4
vid_pixels:
    .set  vid_i, 0
    .rept VID_LOOP_FIRST
    PIXCELL (4*vid_i)
    .set  vid_i, vid_i + 1
    .endr
    beqz  a0, vid_pixels_end
    .rept VID_LOOP_SKIP
    PIXCELL (4*vid_i)
    .set  vid_i, vid_i + 1
    .endr
    addi  a0, a0, -1
    addi  a2, a2, 4 * VID_LOOP_CELLS
    j     vid_pixels
#endif
vid_pixels_end:
#if VID_UNROLLED
    nop                                 /* the last pixel gets its 4 cycles too  */
    nop                                 /* (looped: the "beqz" has seen to that) */
    li    a5, 4
#endif
    sw    a5, (GPIO_BCR - GPIO_BSHR)(a1)        /* video pin low: right border   */
vid_ret:
    mret

/* ----------------------------------------------------------------------
 * vid_frame_isr - TIM1 update interrupt, once per frame at the start of
 *                 VSync (vector 35).  Counts frames, works out where the
 *                 cursor is to be drawn in the coming frame, and resets
 *                 the keyboard receiver if it is stuck in mid-frame.
 * ---------------------------------------------------------------------- */
vid_frame_isr:
    lui   a5, %hi(TIM1_INTFR)
    sh    zero, %lo(TIM1_INTFR)(a5)
    lui   a5, %hi(RAM_ORG)
    lw    a4, V(vid_frames)(a5)
    addi  a4, a4, 1
    sw    a4, V(vid_frames)(a5)
    lbu   a3, V(vid_blink)(a5)
    and   a4, a4, a3
    li    a3, -1                        /* blink phase off, or cursor hidden     */
    beqz  a4, 1f
    lbu   a3, V(term_col)(a5)           /* row and column are taken together,    */
    slli  a3, a3, 2                     /* once per frame: the cursor is in one  */
    sb    a3, V(vid_cpos)(a5)           /* place on all its scan lines           */
    lbu   a3, V(term_row)(a5)
    slli  a3, a3, 5
    addi  a3, a3, VID_CKEY_LOW
1:  sh    a3, V(vid_ckey)(a5)
    /* PS/2 resync (see kbd.S): a frame that is no further than it was
     * one picture ago is the debris of a glitch, not a scan code on its
     * way in (those take 1 ms).                                          */
    lbu   a4, V(kbd_head)(a5)
    andi  a3, a4, 2 * KBD_RING - 2
    slli  a4, a3, 11                    /* which frame: bits 12..15              */
    add   a3, a3, a5
    lhu   a2, V(kbd_buf)(a3)            /* how far it is: bits 0..11             */
    or    a4, a4, a2
    lhu   a2, V(kbd_seen)(a5)
    sh    a4, V(kbd_seen)(a5)
    bne   a4, a2, 2f
    li    a4, 1
    slli  a4, a4, 11                    /* 0x800: empty                          */
    sh    a4, V(kbd_buf)(a3)
2:  mret

/* ----------------------------------------------------------------------
 * video_off - stop drawing: no line interrupts, the whole CPU for the
 *             foreground.  HSync, VSync and the frame counter keep
 *             running, so the monitor stays in sync on a black picture.
 *             The keyboard clock gets its own interrupt meanwhile.
 * video_on  - start drawing again.
 *
 * in: -   out: -   clobbers: a4, a5   (preserves x3, x4, x5, x8, x9, sp)
 * ---------------------------------------------------------------------- */
video_off:
    lui   a5, %hi(TIM2_BASE)
    sh    zero, TIM_DMAINTENR(a5)       /* no more line interrupts               */
    lui   a5, %hi(PFIC_BASE)
    lui   a4, %hi(1 << IRQ_EXTI7_0)
    sw    a4, PFIC_IENR1(a5)            /* keyboard clock interrupt on           */
    ret

video_on:
    lui   a5, %hi(PFIC_BASE)
    lui   a4, %hi(1 << IRQ_EXTI7_0)
    sw    a4, PFIC_IRER1(a5)            /* keyboard clock interrupt off: the     */
    lui   a5, %hi(TIM2_BASE)            /* line interrupt does that job again    */
    sh    zero, TIM_INTFR(a5)           /* no stale request: start on a line start */
    li    a4, 1
    sh    a4, TIM_DMAINTENR(a5)         /* UIE: update interrupt enable          */
    ret
