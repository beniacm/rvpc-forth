/*
 * kbd.S - PS/2 keyboard for the Olimex RVPC: clock interrupt, scan code
 *         set 2 decoding (US layout), key ring buffer, kbd_poll, kbd_key
 *
 * Copyright (C) 2026 the rvpc-forth authors
 *
 * The pin use (clock on PD1 = EXTI line 1, falling edge; data on PA2) and
 * the unshifted scan code table follow keyboard.c of the RVPC project,
 * https://github.com/OLIMEX/RVPC, Copyright (c) 2024 Olimex Ltd.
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
 * A PS/2 frame is 11 bits, each valid at a falling clock edge: start (0),
 * 8 data bits LSB first, odd parity, stop (1).
 *
 * Who looks at the clock.  A falling edge on PD1 sets the EXTI line 1
 * flag.  While the screen is on, that flag is not allowed to interrupt:
 * the video line interrupt looks at it once per scan line, before it
 * does anything else (macro KBDEDGE in rvpc.inc).  So the keyboard costs
 * no interrupt entry and cannot delay a scan line; the time it takes is
 * time the line interrupt would otherwise spend waiting for the left
 * edge of the picture.  The data line is sampled up to one scan line
 * (28.5 us in mode 31, 21.4 us in mode 23) after the edge; a keyboard
 * holds it for the low phase of the clock, 30..50 us by the PS/2
 * specification (ASSUMED to hold for the keyboard in use), and two
 * clock edges are 60..100 us apart, so none is missed.  With video_off
 * there are no line interrupts; then the EXTI interrupt is enabled and
 * runs the same code within microseconds of the edge.
 *
 * Receiver: the frames go into a ring of 16-bit slots, kbd_buf.  The
 * slot at kbd_head is a shift register that starts as 0x800 and is
 * shifted right at every clock edge, the data bit entering at bit 11.
 * When the marker bit falls into bit 0 the frame is complete:
 *      bit 0 marker (1), bit 1 start, bits 2..9 data, bit 10 parity,
 *      bit 11 stop
 * and kbd_head moves on to the next slot, which kbd_poll has left as
 * 0x800.  No bit counter is needed, and the work per edge is short: at
 * most 34 cycles in the simulator, 10 on a scan line without an edge.
 *
 * Resync: the frame interrupt (video.S) empties a slot that has been
 * standing half full for a whole frame time (13..36 ms), so a glitch on
 * the clock line costs the key events of the next 36 ms at most.  No
 * other timer is needed.
 *
 * Everything else is done by kbd_poll, in the foreground: frames with a
 * wrong start, parity or stop bit are dropped, the others decoded (scan
 * code set 2, US layout).  kbd_head counts on without regard to
 * kbd_tail.  If the program does not poll and more than KBD_RING - 1
 * frames arrive, the receiver runs into frames not yet fetched and
 * spoils them; kbd_poll sees that from the distance of the two, empties
 * the ring and forgets all modifiers (the release of Shift or Ctrl may
 * be among the lost), so they cannot stay stuck.
 *
 * Key codes: ASCII; Enter 13, Backspace 8, Tab 9, Esc 27; Ctrl with
 * A-Z [ \ ] ^ _ and a-z gives 1..31; F1..F12 give 0x81..0x8C (F7 has
 * scan code 0x83 and is not decoded).  The cursor keys give KEY_UP,
 * KEY_LEFT, KEY_DOWN, KEY_RIGHT: 0xC9..0xCC, which is "I", "J", "K",
 * "L" with bit 7 set, so that AND with 0x7F makes those letters of
 * them.  Keypad digits and "." always give digits (no Num Lock).  The
 * other 0xE0-prefixed keys (Ins, Del, ..., keypad Enter and "/") are
 * ignored, except right Ctrl.  Alt is ignored.
 * Caps Lock (KBD_CAPSLOCK) inverts the case of letters; the LED cannot
 * be lit because nothing is ever sent to the keyboard.
 * ----------------------------------------------------------------------
 */

/* ----------------------------------------------------------------------
 * kbd_isr - EXTI7_0 interrupt (vector 20), enabled only with video_off
 *
 * Interrupt context; uses t0, a0, a2-a5.  A stale request (the flag
 * already served by the line interrupt) does nothing.
 * ---------------------------------------------------------------------- */
kbd_isr:
    lui   t0, %hi(RAM_ORG)
    KBDEDGE 1f
1:  mret

/* ----------------------------------------------------------------------
 * kbd_poll - fetch a key code if there is one
 *
 * in: -   out: a0 = key code, or 0 if no key is waiting
 * clobbers: a1, a2, a3, a4, a5   (preserves x3, x4, x5, x8, x9, sp, t1, t2)
 *
 * Checks and decodes the frames received since the last call until one
 * of them gives a key code.
 * ---------------------------------------------------------------------- */
kbd_poll:
    lui   a5, %hi(RAM_ORG)
kbd_next:
    lbu   a3, V(kbd_tail)(a5)
    lbu   a0, V(kbd_head)(a5)
    sub   a0, a0, a3
    andi  a0, a0, 0xFF                  /* 2 * the number of frames waiting      */
    beqz  a0, kbd_ret                   /* none: return 0                        */
    addi  a0, a0, -2 * KBD_RING
    bgez  a0, kbd_overrun
    andi  a0, a3, 2 * KBD_RING - 2
    add   a0, a0, a5
    lhu   a2, V(kbd_buf)(a0)            /* a2 = the frame                        */
    li    a1, 1
    slli  a1, a1, 11
    sh    a1, V(kbd_buf)(a0)            /* 0x800: the slot is empty again        */
    addi  a3, a3, 2
    sb    a3, V(kbd_tail)(a5)

    andi  a1, a2, 3
    addi  a1, a1, -1
    bnez  a1, kbd_next                  /* marker not 1 or start bit not 0: drop */
    lui   a4, 1
    srli  a4, a4, 1
    xor   a4, a4, a2                    /* stop bit inverted: bit 11 = 0 if good */
    srli  a3, a4, 8                     /* parity of bits 0..11 into bit 0: good */
    xor   a3, a3, a4                    /* = marker 1 + start 0 + (data, parity: */
    srli  a1, a3, 4                     /* odd) 1 + inverted stop 0 = even       */
    xor   a3, a3, a1
    srli  a1, a3, 2
    xor   a3, a3, a1
    srli  a1, a3, 1
    xor   a3, a3, a1                    /* bit 0 = 1: parity error               */
    srli  a1, a4, 11                    /* bit 0 = 1: stop bit was 0             */
    or    a3, a3, a1
    andi  a3, a3, 1
    bnez  a3, kbd_next                  /* either: drop the frame                */
    srli  a2, a2, 2
    andi  a2, a2, 0xFF                  /* a2 = scan code                        */

    lbu   a4, V(kbd_flags)(a5)
    li    a3, 0xF0
    beq   a2, a3, kbd_brk
    li    a3, 0xE0
    beq   a2, a3, kbd_ext
    andi  a1, a4, KF_BRK | KF_EXT       /* a1 = prefixes of this code            */
    andi  a4, a4, ~(KF_BRK | KF_EXT)
    sb    a4, V(kbd_flags)(a5)          /* ... which are now used up             */

    li    a0, KF_CTRL
    li    a3, 0x14
    beq   a2, a3, kbd_mod               /* Ctrl, left or (E0 14) right           */
    andi  a3, a1, KF_EXT
    bnez  a3, kbd_arrow                 /* another extended key or a fake shift  */
    li    a0, KF_LSH
    li    a3, 0x12
    beq   a2, a3, kbd_mod
    li    a0, KF_RSH
    li    a3, 0x59
    beq   a2, a3, kbd_mod
    bnez  a1, kbd_next                  /* release of an ordinary key            */
#if KBD_CAPSLOCK
    li    a3, 0x58
    bne   a2, a3, 1f
    xori  a4, a4, KF_CAPS
    j     kbd_setflags
1:
#endif
    /* --- an ordinary key went down: scan code -> key code ------------ */
    li    a3, KBD_MAP_LEN
    bgeu  a2, a3, kbd_next
    lui   a3, %hi(kbd_map)
    addi  a3, a3, %lo(kbd_map)
    add   a3, a3, a2
    lbu   a2, 0(a3)                     /* unshifted code                        */
    beqz  a2, kbd_next                  /* no such key                           */
    andi  a1, a4, KF_LSH | KF_RSH
    snez  a1, a1                        /* a1 = 1 if a Shift key is down         */
    addi  a3, a2, -'a'
    li    a0, 26
    bgeu  a3, a0, 2f
#if KBD_CAPSLOCK
    srli  a3, a4, KF_CAPS_BIT           /* letter: Shift XOR Caps Lock           */
    xor   a1, a1, a3
    andi  a1, a1, 1
#endif
    beqz  a1, kbd_ctrl
    addi  a2, a2, 'A' - 'a'
    j     kbd_ctrl
2:  beqz  a1, kbd_ctrl
    lui   a3, %hi(kbd_shifted)          /* not a letter: look for a shifted form */
    addi  a3, a3, %lo(kbd_shifted)
3:  lbu   a0, 0(a3)
    beqz  a0, kbd_ctrl                  /* it has none                           */
    addi  a3, a3, 2
    bne   a0, a2, 3b
    lbu   a2, -1(a3)
kbd_ctrl:
    andi  a3, a4, KF_CTRL
    beqz  a3, 4f
    addi  a3, a2, -0x40
    li    a0, 0x40
    bgeu  a3, a0, 4f                    /* only 0x40..0x7F have control codes    */
    andi  a2, a2, 0x1F
    beqz  a2, kbd_next                  /* Ctrl-@ and Ctrl-`: 0 means "no key"   */
4:  mv    a0, a2
    ret

kbd_arrow:                              /* a2 = the code behind E0, a1 = prefixes */
    addi  a1, a1, -KF_EXT
    bnez  a1, kbd_far                   /* a release                             */
    addi  a3, a2, -0x75
    li    a0, KEY_UP
    beqz  a3, 5f                        /* E0 75                                 */
    addi  a3, a3, 0x75 - 0x6B
    addi  a0, a0, 1
    beqz  a3, 5f                        /* E0 6B: left                           */
    addi  a3, a3, 0x6B - 0x72
    addi  a0, a0, 1
    beqz  a3, 5f                        /* E0 72: down                           */
    addi  a3, a3, 0x72 - 0x74
    addi  a0, a0, 1
    bnez  a3, kbd_far                   /* not E0 74 (right): no such key        */
5:  ret

kbd_mod:                                /* a0 = modifier bit, a1 = prefixes      */
    or    a4, a4, a0                    /* pressed                               */
    andi  a1, a1, KF_BRK
    beqz  a1, kbd_setflags
    xor   a4, a4, a0                    /* released                              */
    j     kbd_setflags
kbd_brk:
    ori   a4, a4, KF_BRK
    j     kbd_setflags
kbd_ext:
    ori   a4, a4, KF_EXT
kbd_setflags:
    sb    a4, V(kbd_flags)(a5)
kbd_far:                                /* (in reach of the short branches)      */
    j     kbd_next

kbd_overrun:                            /* (also the way drv_init sets up)       */
    lbu   a4, V(kbd_head)(a5)
    sb    a4, V(kbd_tail)(a5)
    addi  a0, a5, V(kbd_buf)            /* all slots empty                       */
    li    a1, 1
    slli  a1, a1, 11
    li    a3, KBD_RING
1:  sh    a1, 0(a0)
    addi  a0, a0, 2
    addi  a3, a3, -1
    bnez  a3, 1b
    lbu   a4, V(kbd_flags)(a5)          /* what is held down is no longer        */
    andi  a4, a4, KF_CAPS               /* known, so nothing is                  */
    sb    a4, V(kbd_flags)(a5)
    li    a0, 0
kbd_ret:
    ret

/* ----------------------------------------------------------------------
 * kbd_key - wait for a key
 *
 * in: -   out: a0 = key code (never 0)
 * clobbers: a1, a2, a3, a4, a5, t1     (preserves x3, x4, x5, x8, x9, sp, t2)
 * ---------------------------------------------------------------------- */
kbd_key:
    mv    t1, ra
1:  jal   kbd_poll
    beqz  a0, 1b
    jr    t1

/* ----------------------------------------------------------------------
 * Scan code set 2 -> unshifted key code, for scan codes 0x00..0x78.
 * 0 = no key.
 * ---------------------------------------------------------------------- */
    .equ KF, 0x80                       /* function key n -> 0x80 + n            */
kbd_map:
    /*        x0    x1    x2    x3    x4    x5    x6    x7    x8    x9    xA    xB    xC    xD    xE    xF  */
    .byte      0, KF+9,    0, KF+5, KF+3, KF+1, KF+2,KF+12,    0,KF+10, KF+8, KF+6, KF+4,    9,  '`',    0   /* 0x */
    .byte      0,    0,    0,    0,    0,  'q',  '1',    0,    0,    0,  'z',  's',  'a',  'w',  '2',    0   /* 1x */
    .byte      0,  'c',  'x',  'd',  'e',  '4',  '3',    0,    0,  ' ',  'v',  'f',  't',  'r',  '5',    0   /* 2x */
    .byte      0,  'n',  'b',  'h',  'g',  'y',  '6',    0,    0,    0,  'm',  'j',  'u',  '7',  '8',    0   /* 3x */
    .byte      0,  ',',  'k',  'i',  'o',  '0',  '9',    0,    0,  '.',  '/',  'l',  ';',  'p',  '-',    0   /* 4x */
    .byte      0,    0, 0x27,    0,  '[',  '=',    0,    0,    0,    0,   13,  ']',    0, 0x5C,    0,    0   /* 5x */
    .byte      0,    0,    0,    0,    0,    0,    8,    0,    0,  '1',    0,  '4',  '7',    0,    0,    0   /* 6x */
    .byte    '0',  '.',  '2',  '5',  '6',  '8',   27,    0,KF+11                                           /* 7x */
kbd_map_end:
    .if (kbd_map_end - kbd_map) != KBD_MAP_LEN
    .error "kbd_map must have KBD_MAP_LEN entries"
    .endif

/* Pairs "unshifted, shifted" for the keys that are not letters; 0 ends. */
kbd_shifted:
    .byte  '1', '!',  '2', '@',  '3', '#',  '4', '$',  '5', '%',  '6', '^'
    .byte  '7', '&',  '8', '*',  '9', '(',  '0', ')',  '-', '_',  '=', '+'
    .byte  '[', '{',  ']', '}', 0x5C, '|',  ';', ':', 0x27, '"',  ',', '<'
    .byte  '.', '>',  '/', '?',  '`', '~'
    .byte  0
    .balign 2
