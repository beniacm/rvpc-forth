/*
 * demo.S - proof-of-concept main program for the RVPC terminal drivers:
 *          key echo, foreground load meter, FAST-mode and flash-write tests
 *
 * Copyright (C) 2026 the rvpc-forth authors
 *
 * The flash programming and page erase sequences follow I! and IERASE of
 * RV003eForth, Copyright (C) 2026 Wolfgang Strauss (wost), GPL-3.0-or-later.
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
 * What you should see
 *
 *   RVPC 31x18@56Hz U    nnnn       mode; U = unrolled, L = looped pixels
 *   drv  nnnn font  1024            flash bytes: drivers / font (768 without TERM_GFX)
 *   ram   nnn all   nnnn            driver RAM bytes / whole image in flash
 *   F1 fast F2 prog F3 era
 *   _                               blinking cursor; typed keys appear here
 *                                   (the cursor keys as ^ < v >)
 *
 * and, at the right end of the top line, a number that is rewritten once
 * a second: how many times the main loop below went round during the last
 * video frame.  It measures the CPU time the video interrupt leaves.
 *
 *   F1  video_off for 2 seconds, then video_on and "fast nnnnnn": the
 *       same count for the last frame without video.
 *   F2  programs 0x1234 into the first erased 16-bit cell of the last
 *       flash page (0x3FC0..0x3FFF) with video running, and prints
 *       "W aaaa=vvvv" (address, value read back).  Watch the picture.
 *   F3  erases that page, prints "E 3FC0=FFFF".
 *
 * The main program deliberately keeps its state in the four registers
 * the Forth kernel reserves (x3 = gp, x4 = tp, x8 = s0, x9 = s1) and in
 * two stack slots: if a driver routine or an interrupt damaged any of
 * them, the meter or the key handling would visibly go wrong.
 *      s0  loop iterations in the current frame
 *      s1  frame counter value last seen
 *      gp  frames until the next meter update
 *      tp  frames of FAST mode left, 0 = video on
 *      0(sp)  iterations counted in the last complete frame
 *      4(sp)  address used by the flash tests
 * ----------------------------------------------------------------------
 */

#if VID_MODE == 31
#define MODE_STR "31x18@56Hz"
#else
#define MODE_STR "23x18@75Hz"
#endif
#if VID_UNROLLED
#define PIX_STR "U"
#else
#define PIX_STR "L"
#endif

    .equ TEST_PAGE, FLASH_SIZE - FLASH_PAGE     /* last 64-byte page of the flash */

    .macro LA reg, sym
    lui   \reg, %hi(\sym)
    addi  \reg, \reg, %lo(\sym)
    .endm

main:
    addi  sp, sp, -8
    jal   term_cls
    LA    a0, msg_banner
    jal   puts
    li    s0, 0
    li    tp, 0
    li    gp, VID_HZ
    lui   a5, %hi(RAM_ORG)
    lw    s1, V(vid_frames)(a5)

main_loop:
    addi  s0, s0, 1
    jal   kbd_poll
    bnez  a0, main_key
    lui   a5, %hi(RAM_ORG)
    lw    a4, V(vid_frames)(a5)
    beq   a4, s1, main_loop

    mv    s1, a4                        /* a frame has ended                     */
    sw    s0, 0(sp)                     /* loop iterations during it             */
    li    s0, 0
    beqz  tp, 1f
    addi  tp, tp, -1
    bnez  tp, 1f
    jal   video_on                      /* FAST mode is over                     */
    LA    a0, msg_fast
    jal   puts
    lw    a0, 0(sp)
    jal   put_dec
    LA    a0, msg_crlf
    jal   puts
1:  addi  gp, gp, -1
    bnez  gp, main_loop
    li    gp, VID_HZ                    /* once a second: show the meter         */
    lui   a5, %hi(RAM_ORG)
    lbu   a4, V(term_row)(a5)
    lbu   a3, V(term_col)(a5)
    sb    a4, 4(sp)                     /* (the flash test address is not in use now) */
    sb    a3, 5(sp)
    li    a0, 0
    li    a1, VID_COLS - 6
    jal   term_at                       /* top line, right end                   */
    lw    a0, 0(sp)
    jal   put_dec
    lbu   a0, 4(sp)
    lbu   a1, 5(sp)
    jal   term_at                       /* cursor back where it was              */
    j     main_loop

main_key:
    li    a5, KEY_F1
    beq   a0, a5, key_f1
    li    a5, KEY_F2
    beq   a0, a5, key_f2
    li    a5, KEY_F3
    beq   a0, a5, key_f3
    li    a5, 13
    beq   a0, a5, key_enter
    li    a5, 8
    beq   a0, a5, key_bs
    addi  a5, a0, -KEY_UP               /* cursor keys show as ^ < v >           */
    li    a4, 4
    bgeu  a5, a4, 1f
    LA    a4, msg_arrows
    add   a4, a4, a5
    lbu   a0, 0(a4)
1:  li    a5, 0x80
    bgeu  a0, a5, main_loop             /* other function keys                   */
    jal   term_emit
    j     main_loop

key_enter:
    LA    a0, msg_crlf
    j     key_puts
key_bs:
    LA    a0, msg_bs
key_puts:
    jal   puts
    j     main_loop

key_f1:
    jal   video_off
    li    tp, 2 * VID_HZ
    j     main_loop

key_f2:
    li    a0, TEST_PAGE
    addi  a4, a0, FLASH_PAGE
    li    a3, 0xFFFF
1:  lhu   a2, 0(a0)
    beq   a2, a3, 2f                    /* an erased cell                        */
    addi  a0, a0, 2
    bne   a0, a4, 1b
    LA    a0, msg_full
    j     key_puts
2:  sw    a0, 4(sp)
    li    a1, 0x1234
    jal   flash_prog16
    li    a0, 'W'
key_report:                             /* "<a0> aaaa=vvvv"                      */
    jal   term_emit
    li    a0, ' '
    jal   term_emit
    lw    a0, 4(sp)
    jal   put_hex4
    li    a0, '='
    jal   term_emit
    lw    a5, 4(sp)
    lhu   a0, 0(a5)
    jal   put_hex4
    j     key_enter

key_f3:
    li    a0, TEST_PAGE
    sw    a0, 4(sp)
    jal   flash_erase64
    li    a0, 'E'
    j     key_report

/* ----------------------------------------------------------------------
 * puts - print a 0-terminated string through term_emit.  The bytes 1..4
 *        in the string print entry 1..4 of the table "sizes" in decimal.
 * in: a0 -> string     clobbers: a0-a5, t1, t2
 * ---------------------------------------------------------------------- */
puts:
    addi  sp, sp, -8
    sw    ra, 4(sp)
1:  sw    a0, 0(sp)
    lbu   a0, 0(a0)
    beqz  a0, 3f
    li    a4, 5
    bgeu  a0, a4, 2f
    slli  a0, a0, 2
    LA    a4, sizes - 4
    add   a4, a4, a0
    lw    a0, 0(a4)
    jal   put_dec
    j     4f
2:  jal   term_emit
4:  lw    a0, 0(sp)
    addi  a0, a0, 1
    j     1b
3:  lw    ra, 4(sp)
    addi  sp, sp, 8
    ret

/* ----------------------------------------------------------------------
 * put_dec - print a0 (0..999999) as 6 characters, leading zeros blank
 * clobbers: a0-a5, t1, t2      (relies on term_emit preserving a1, t1, t2)
 * ---------------------------------------------------------------------- */
put_dec:
    addi  sp, sp, -4
    sw    ra, 0(sp)
    mv    t1, a0
    LA    t2, pow10
    li    a1, 0                         /* non-zero once a digit must show       */
1:  lw    a4, 0(t2)
    beqz  a4, 5f
    addi  t2, t2, 4
    li    a0, '0'
2:  bltu  t1, a4, 3f                    /* no divide instruction: subtract       */
    sub   t1, t1, a4
    addi  a0, a0, 1
    j     2b
3:  addi  a3, a0, -'0'
    or    a1, a1, a3
    addi  a4, a4, -1
    seqz  a4, a4                        /* the units digit always shows          */
    or    a1, a1, a4
    bnez  a1, 4f
    li    a0, ' '
4:  jal   term_emit
    j     1b
5:  lw    ra, 0(sp)
    addi  sp, sp, 4
    ret

/* ----------------------------------------------------------------------
 * put_hex4 - print the low 16 bits of a0 as 4 hex digits
 * clobbers: a0, a2-a5, t1, t2
 * ---------------------------------------------------------------------- */
put_hex4:
    addi  sp, sp, -4
    sw    ra, 0(sp)
    slli  t1, a0, 16
    li    t2, 4
1:  srli  a0, t1, 28
    slli  t1, t1, 4
    addi  a0, a0, '0'
    li    a4, '9' + 1
    bltu  a0, a4, 2f
    addi  a0, a0, 'A' - '9' - 1
2:  jal   term_emit
    addi  t2, t2, -1
    bnez  t2, 1b
    lw    ra, 0(sp)
    addi  sp, sp, 4
    ret

/* ----------------------------------------------------------------------
 * flash_prog16 - program one 16-bit word ("standard programming")
 * in: a0 = address in flash, even, 0..0x3FFE; the cell must be erased
 *     a1 = value                      clobbers: a2-a5, t1
 *
 * flash_erase64 - erase one 64-byte page ("fast" page erase)
 * in: a0 = address of the page, a multiple of 64
 *                                     clobbers: a2-a5, t1
 *
 * Both wait for the flash controller (about 3 ms).  Interrupts stay
 * enabled; whether the CPU can run interrupt handlers out of flash while
 * the controller is busy is exactly what the F2/F3 test is to show.
 * ---------------------------------------------------------------------- */
flash_prog16:
    jal   t1, flash_unlock
    li    a2, 1
    sw    a2, FLASH_CTLR(a5)            /* PG                                    */
    lui   a2, %hi(FLASH_ALIAS)
    add   a2, a2, a0
    sh    a1, 0(a2)                     /* the write starts the programming      */
    j     flash_finish

flash_erase64:
    jal   t1, flash_unlock
    sw    a4, FLASH_MODEKEYR(a5)        /* unlock the fast mode too              */
    sw    a3, FLASH_MODEKEYR(a5)
    lui   a2, 0x20                      /* FTER (bit 17)                         */
    sw    a2, FLASH_CTLR(a5)
    lui   a4, %hi(FLASH_ALIAS)
    add   a4, a4, a0
    sw    a4, FLASH_ADDR(a5)
    addi  a2, a2, 0x40                  /* FTER | STRT (bit 6)                   */
    sw    a2, FLASH_CTLR(a5)
flash_finish:
1:  lw    a2, FLASH_STATR(a5)
    andi  a2, a2, 1                     /* BSY                                   */
    bnez  a2, 1b
    lw    a2, FLASH_STATR(a5)
    sw    a2, FLASH_STATR(a5)           /* clear EOP (write 1 to clear)          */
    li    a2, 0x8080
    sw    a2, FLASH_CTLR(a5)            /* FLOCK | LOCK; PG, FTER off            */
    ret

flash_unlock:                           /* returns through t1                    */
    lui   a5, %hi(FLASH_BASE)
    li    a4, FLASH_KEY1
    li    a3, FLASH_KEY2
    sw    a4, FLASH_KEYR(a5)
    sw    a3, FLASH_KEYR(a5)
    jr    t1

/* ---------------------------------------------------------------------- */
    .balign 4
pow10:
    .word 100000, 10000, 1000, 100, 10, 1, 0
sizes:
    .word font - vectors                /* 1: drivers: startup, video, keyboard, terminal */
    .word font_end - font               /* 2: font                               */
    .word DRV_RAM_SIZE                  /* 3: driver RAM                         */
    .word image_end - vectors           /* 4: everything, this demo included     */

msg_banner:
    .ascii "RVPC ", MODE_STR, " ", PIX_STR, "\r\n"
    .ascii "drv\001 font\002\r\n"
    .ascii "ram\003 all\004\r\n"
    .ascii "F1 fast F2 prog F3 era"
msg_crlf:
    .asciz "\r\n"
msg_fast:
    .asciz "fast"
msg_full:
    .asciz "page full\r\n"
msg_bs:
    .asciz "\b \b"
msg_arrows:
    .ascii "^<v>"                       /* KEY_UP, KEY_LEFT, KEY_DOWN, KEY_RIGHT */
