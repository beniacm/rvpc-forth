/*
 * term.S - terminal layer on the text screen: term_emit, term_cls, term_at
 *
 * Copyright (C) 2026 the rvpc-forth authors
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
 * The screen is VID_ROWS x VID_COLS characters at vid_screen, row by row,
 * one character code per byte.  Codes 0x20..0x7F have glyphs (font.inc;
 * 0x7F is an arrow down) and, with TERM_GFX, 0x80..0x9F (gfx.inc: the
 * TERM_GFX_N quarter blocks, then TERM_USR_N characters of the user,
 * which are full blocks as long as nothing has written them); anything
 * else stored there directly shows as garbage (but does no harm).
 * The cursor is at (term_row, term_col); both are always inside the
 * screen, because the video interrupt uses them at any moment.  Write to
 * them only through term_at.
 *
 * All routines here are leaf routines, called with "jal", use no stack,
 * and preserve x3, x4, x5, x8, x9, sp and also a1, t1, t2 unless noted.
 * ----------------------------------------------------------------------
 */

/* ----------------------------------------------------------------------
 * term_emit - write one character at the cursor
 *
 * in:  a0 = character (bits 8 and up are ignored; without TERM_GFX
 *           bit 7 too)
 *        32..127  shown at the cursor; the cursor moves right and, after
 *                 the last column, to the start of the next line
 *                 (scrolling if that was the last line)
 *       128..159  graphics, shown the same way (TERM_GFX; the last
 *                 one is 127 + TERM_GFX_N + TERM_USR_N)
 *       160..255  ignored (TERM_GFX)
 *        13 CR    cursor to the start of the line
 *        10 LF    cursor down, same column; at the bottom the screen
 *                 scrolls up one line instead
 *         8 BS    cursor left, nothing erased; no effect in column 0
 *        12 FF    clear the screen, cursor home
 *        others   ignored
 * out: -
 * clobbers: a0, a2, a3, a4, a5
 * ---------------------------------------------------------------------- */
term_emit:
#if TERM_GFX
    andi  a0, a0, 0xFF
    li    a2, 0x80 + TERM_GFX_N + TERM_USR_N
    bgeu  a0, a2, te_ret
#else
    andi  a0, a0, 0x7F
#endif
    lui   a5, %hi(RAM_ORG)
    lbu   a3, V(term_col)(a5)
    lbu   a4, V(term_row)(a5)
    li    a2, ' '
    bgeu  a0, a2, te_print
    addi  a0, a0, -8
    beqz  a0, te_bs
    addi  a0, a0, -2
    beqz  a0, te_lf                     /* 10 */
    addi  a0, a0, -2
    beqz  a0, term_cls                  /* 12 */
    addi  a0, a0, -1
    bnez  a0, te_ret
    li    a3, 0                         /* 13 */
    j     te_setcol
te_bs:
    beqz  a3, te_ret
    addi  a3, a3, -1
te_setcol:
    sb    a3, V(term_col)(a5)
te_ret:
    ret

te_print:
    MULCOLS a2, a4
    add   a2, a2, a3
    add   a2, a2, a5
    sb    a0, V(vid_screen)(a2)
    addi  a3, a3, 1
    li    a2, VID_COLS
    bltu  a3, a2, te_setcol
    sb    zero, V(term_col)(a5)         /* line full: wrap = CR, LF              */
te_lf:
    addi  a4, a4, 1
    li    a2, VID_ROWS
    bgeu  a4, a2, te_scroll
    sb    a4, V(term_row)(a5)
    ret

te_scroll:                              /* the cursor stays on the last row      */
    addi  a2, a5, V(vid_screen)
    addi  a3, a2, VID_COLS * (VID_ROWS - 1)
1:  lbu   a4, VID_COLS(a2)              /* byte by byte: a row is 31 or 23 bytes */
    sb    a4, 0(a2)                     /* and this CPU traps unaligned words    */
    addi  a2, a2, 1
    bne   a2, a3, 1b
    addi  a3, a3, VID_COLS              /* then blank the last row               */
te_fill:                                /* spaces from a2 up to a3               */
    li    a4, ' '
1:  sb    a4, 0(a2)
    addi  a2, a2, 1
    bne   a2, a3, 1b
    ret

/* ----------------------------------------------------------------------
 * term_cls - clear the screen, cursor to row 0, column 0
 *
 * in: -   out: -   clobbers: a2, a3, a4, a5
 * ---------------------------------------------------------------------- */
term_cls:
    lui   a5, %hi(RAM_ORG)
    sb    zero, V(term_row)(a5)
    sb    zero, V(term_col)(a5)
    addi  a2, a5, V(vid_screen)
    addi  a3, a2, VID_COLS * VID_ROWS
    j     te_fill

/* ----------------------------------------------------------------------
 * term_at - move the cursor
 *
 * in:  a0 = row 0..VID_ROWS-1, a1 = column 0..VID_COLS-1
 *      (a position outside the screen is ignored)
 * out: -   clobbers: a5
 * ---------------------------------------------------------------------- */
term_at:
    li    a5, VID_ROWS
    bgeu  a0, a5, 1f
    li    a5, VID_COLS
    bgeu  a1, a5, 1f
    lui   a5, %hi(RAM_ORG)
    sb    a0, V(term_row)(a5)
    sb    a1, V(term_col)(a5)
1:  ret
