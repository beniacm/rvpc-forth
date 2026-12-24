/*
 * rvpc.inc - configuration, tunable timing constants, RAM layout and
 *            register addresses for the RVPC terminal drivers
 *
 * Target: Olimex RVPC (WCH CH32V003J4M6, QingKe V2A, RV32EC + Zicsr)
 *
 * Copyright (C) 2026 the rvpc-forth authors
 * Video timing values and the sync generation scheme are derived from the
 * RVPC project, https://github.com/OLIMEX/RVPC
 *   Copyright (c) 2024 Olimex Ltd
 *   Copyright (c) 2024 Curtis Whitley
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
 */

/* ======================================================================
 * 1. BUILD OPTIONS  (set from the Makefile: make MODE=31|23 PIX=unrolled|looped)
 * ====================================================================== */

#ifndef VID_MODE
#define VID_MODE 31             /* 31 = 31x18 text at 56 Hz, 23 = 23x18 at 75 Hz */
#endif

#ifndef VID_UNROLLED
#define VID_UNROLLED 1          /* 1 = one copy of the pixel code per column      */
#endif                          /* 0 = VID_LOOP_CELLS copies, looped              */

#ifndef VID_CURSOR_ULINE
#define VID_CURSOR_ULINE 0      /* 0 = block cursor, 1 = underline (as Olimex)    */
#endif

#ifndef KBD_CAPSLOCK
#define KBD_CAPSLOCK 1          /* 1 = Caps Lock toggles letter case (no LED!)    */
#endif

#ifndef TERM_GFX
#define TERM_GFX 1              /* 1 = graphics characters 0x80..0x9F (gfx.inc,   */
#endif                          /*     256 bytes of flash); 0 = none              */
    .equ TERM_GFX_N, 16         /* 0x80..0x8F: the glyphs in gfx.inc, the quarter */
                                /* blocks (tools/mkgfx.py makes them; gfx.inc     */
                                /* checks this number)                            */
    .equ TERM_USR_N, 16         /* 0x90..0x9F: the user's characters behind them, */
                                /* erased flash in the image (the Forth's GLYPH!  */
                                /* writes them).  term_emit shows the codes up to */
                                /* 0x80 + TERM_GFX_N + TERM_USR_N - 1             */

#ifndef SND_BEEP
#define SND_BEEP 1              /* 1 = buzzer tones from a SysTick interrupt      */
#endif                          /*     (snd.S, about 150 bytes); 0 = none         */

#if VID_MODE != 31 && VID_MODE != 23
#error "VID_MODE must be 31 or 23"
#endif

/* ======================================================================
 * 2. TUNABLE TIMING CONSTANTS  -  everything that may need adjusting on
 *    a real monitor is in this section.
 *
 * Clock: SYSCLK = HCLK = 48 MHz (HSI 24 MHz x 2), 1 cycle = 20.83 ns.
 * TIM2 counts HCLK unprescaled, so TIM2_CNT is "CPU cycles since the
 * start of HSync" and the line interrupt can place the picture to the
 * cycle (see video.S).  TIM1 counts scan lines.
 *
 * The line and frame periods are Olimex's, which their boards are known
 * to work with.  (They write 1024/3 = 341, 1024/4 = 256 and 625 into the
 * auto-reload registers of timers that count ARR+1 ticks of 4 cycles, so
 * their real periods are 1368 / 1028 cycles and 626 lines - 0.4 % off
 * VESA, well inside the tolerance of the HSI oscillator.  Here the real
 * periods are the constants, and ARR = period - 1 is programmed.)
 *
 * Mode 31 (Olimex VGA_MODE_31x18_56Hz; VESA 800x600@56, 36 MHz dots)
 *   line   = VID_H_PERIOD = 1368 cycles = 28.50 us -> 35.088 kHz
 *            (VESA: 1024 dots = 28.44 us = 1365.3 cycles)
 *   sync   = VID_H_SYNC = 96 cycles           (VESA 72 dots = 96)
 *   VESA back porch 128 dots = 171 cycles, active 800 dots = 1067
 *   cycles: the active area is cycles 267..1333 of the line.
 *   frame  = VID_V_LINES = 626 lines -> 56.05 Hz   (VESA 625, 56.25 Hz)
 *
 * Mode 23 (Olimex VGA_MODE_23x18_75Hz; VESA 800x600@75, 49.5 MHz dots)
 *   line   = 1028 cycles = 21.42 us -> 46.693 kHz  (VESA: 1024 cycles)
 *   sync   = 72 cycles                        (VESA 80 dots = 78)
 *   VESA back porch 160 dots = 155 cycles, active 800 dots = 776
 *   cycles: the active area is cycles 227..1002 of the line.
 *   frame  = 626 lines -> 74.59 Hz                 (VESA 625, 75.00 Hz)
 *
 * ---- what is NOT known ------------------------------------------------
 * !!  WCH publish no instruction timings for the QingKe V2A.  All cycle
 * !!  figures quoted in these files are what the project's simulator
 * !!  (emu/ch32emu, default cost model) reports; that model is itself an
 * !!  estimate.  "make sim" prints them for every build.
 *
 * What depends on it, and what does not:
 *   - Where the picture starts does NOT: it is VID_HPOS plus a constant.
 *   - A pixel is "and; sw; srli": 4 cycles in the model, a character
 *     cell 33.  31 columns = 1023 cycles, 23 columns = 759 cycles.
 *   - Whether a line's work fits into the line does.  Before the pixels
 *     the handler receives a keyboard bit, if there is one, and expands
 *     characters; that is done 177 (mode 23) or 202 (mode 31) cycles
 *     after the start of HSync in the model, hardware entry included,
 *     and 24 cycles later on a line with a keyboard clock edge.  Then
 *     it waits for VID_HPOS.  After the pixels it needs about 20 cycles
 *     to return.  If on real hardware the work before the pixels takes
 *     longer than VID_HPOS allows, lines are drawn 16 cycles late (all,
 *     or those with a keyboard bit: the picture jitters while a key
 *     goes down or up): raise VID_HPOS.  If the handler returns after
 *     the next line has begun, that line starts late too (never lost,
 *     the request stays pending): lower VID_HPOS, lengthen the line a
 *     little (VID_H_PERIOD), or, for the looped routine, raise
 *     VID_LOOP_CELLS.
 * ====================================================================== */

    .equ VID_TIM_PSC,    0          /* TIM2 prescaler register: 1 tick = 1 cycle            */
    .equ VID_V_LINES,    626        /* scan lines per frame (TIM1 auto-reload + 1)          */
    .equ VID_V_SYNC,     2          /* VSync pulse, lines (TIM1 counts 0 and 1)             */
    .equ VID_ROWS,       18         /* text rows; 18 x 8 glyph rows x 4 scan lines = 576    */

#if VID_MODE == 31
    .equ VID_COLS,       31
    .equ VID_HZ,         56         /* frames per second, rounded (demo timing only)        */
    .equ VID_H_PERIOD,   1368       /* cycles per scan line (TIM2 auto-reload + 1)          */
    .equ VID_H_SYNC,     96         /* HSync pulse, cycles                                  */
#else
    .equ VID_COLS,       23
    .equ VID_HZ,         75
    .equ VID_H_PERIOD,   1028
    .equ VID_H_SYNC,     72
#endif

    /* Looped pixel routine only: how many character cells one turn of
     * the loop draws (1..VID_COLS; flash: 64 bytes per cell).  Each turn
     * costs "beq; addi; j", 8 or 9 cycles in the model, which widen two
     * of the gaps between characters by 2 and 6..7 cycles (a pixel is
     * 4).  The fewer cells, the more turns, the more of them a dearer
     * branch on real hardware would be felt, and the less of the line is
     * left: 4 cells still fit mode 31 in the model, but with 17 cycles
     * to spare; mode 23 has no room for more than one extra turn.        */
#ifndef VID_LOOP_CELLS
#if VID_MODE == 31
#define VID_LOOP_CELLS 8
#else
#define VID_LOOP_CELLS 12
#endif
#endif
    /* cells of the loop that the first turn skips, so that the last turn
     * ends with the last column; and the cells it does draw              */
    .equ VID_LOOP_SKIP,   (VID_COLS + VID_LOOP_CELLS - 1) / VID_LOOP_CELLS * VID_LOOP_CELLS - VID_COLS
    .equ VID_LOOP_FIRST,  VID_LOOP_CELLS - VID_LOOP_SKIP

    /* ASSUMED (simulator figure, "make sim" checks it): cycles from the
     * moment TIM2_CNT reads VID_HPOS to the first pixel on the pin.  Only
     * used to express the defaults below as positions on the line.       */
#if VID_UNROLLED
    .equ VID_HPOS_LAG,   44
#else
    .equ VID_HPOS_LAG,   46
#endif

    /* Horizontal position: the value of TIM2_CNT (cycles since the start
     * of HSync) that the line interrupt waits for before it draws.  The
     * first pixel appears VID_HPOS_LAG cycles later, on every line and
     * whatever the interrupt latency was.  Both ends are tight:
     *   minimum: the handler's work before the pixels must be done by
     *            VID_HPOS + 15, or the line is drawn 16 cycles late.  In
     *            the model the work is done at most 226 cycles after the
     *            start of HSync in mode 31 and 202 in mode 23 (a line
     *            with a keyboard clock edge; 24 less without);
     *   maximum: the handler must have returned before the next line
     *            begins, or that one starts late.
     * Every cycle of VID_HPOS is a cycle per scan line (0.07 .. 0.1 % of
     * the CPU) taken from the foreground program, and a handler that
     * returns late is worse than one whose work is late, so the defaults
     * are near the minimum: the first pixel 267 cycles after the start
     * of HSync in mode 31 (where the VESA active area begins) and 240 in
     * mode 23 (VESA: 227).  In the model the work is then done at least
     * 12 / 10 / 9 / 7 cycles early (mode 31 unrolled / looped, mode 23
     * unrolled / looped), and the handler returns 75 / 46 / 26 / 15
     * cycles before the next line ("make sim" prints that).  Mode 23
     * with the looped routine has little to spare at either end.         */
#if VID_MODE == 31
    .equ VID_HPOS,       267 - VID_HPOS_LAG
#else
    .equ VID_HPOS,       240 - VID_HPOS_LAG
#endif

    /* First scan line (TIM1 count) that shows text.  Olimex: VBACK_PORCH
     * 36, of which their code leaves the first 2 lines dark -> 38.
     * Constraints: >= 4 and VID_VTOP + 576 <= VID_V_LINES.                */
    .equ VID_VTOP,       38

    /* Cursor blink: the cursor shows while (frame counter AND this) is
     * not zero.  0x10 = 16 frames on, 16 off (0.57 s at 56 Hz, 0.43 s at
     * 75 Hz).  Initial value of the RAM variable vid_blink; store 0
     * there to hide the cursor.                                          */
    .equ VID_BLINK,      0x10

    /* Interrupt priorities (PFIC_IPRIOR: bit 7 = preemption level, bit 6
     * = sub-priority, smaller = more urgent).  Video and keyboard are on
     * preemption level 0 and do not interrupt one another.  (The keyboard
     * interrupt is only enabled while the line interrupt is not: kbd.S.)
     * The buzzer is alone on level 1: the other three interrupt its
     * handler - a scan line must not wait for it, see snd.S - and it
     * interrupts none.  So two 48-byte interrupt frames can be on the
     * stack while a tone is on, else one.                                */
    .equ KBD_IRQ_PRIO,   0x00       /* EXTI: PS/2 clock, screen off only                    */
    .equ VID_IRQ_PRIO,   0x40       /* TIM2: scan line, and TIM1: frame                     */
    .equ SND_IRQ_PRIO,   0x80       /* SysTick: buzzer                                      */

/* ======================================================================
 * 3. DERIVED VIDEO CONSTANTS  (do not edit)
 * ====================================================================== */

    .equ VID_CHUNK,      (VID_COLS + 3) / 4     /* characters expanded per scan line: 8 or 6 */
    .equ VID_LB_WORDS,   4 * VID_CHUNK          /* words in one line buffer: 32 or 24        */
    .equ VID_LB_BYTES,   4 * VID_LB_WORDS       /* 128 or 96                                 */
    .equ VID_LB_STRIDE,  128                    /* from one line buffer to the other         */
    .equ VID_VLINES,     VID_ROWS * 8 * 4       /* 576 visible scan lines                    */
    .equ VID_PIX_SET,    0x00040004             /* BSHR: BS2 and BR2 (PC2 = video)           */
    .equ VID_PIX_INV,    0x03FC0000             /* turns 8 copied pixel bits into BR bits    */
    .equ VID_PIX_XOR,    0x03FC03FC             /* inverts the 8 pixels of a buffer word     */

#if VID_CURSOR_ULINE
    .equ VID_CKEY_LOW,   0x1F                   /* cursor on glyph row 7 only                */
    .equ VID_CKEY_MASK,  -1
#else
    .equ VID_CKEY_LOW,   0x03                   /* cursor on all 8 glyph rows                */
    .equ VID_CKEY_MASK,  ~0x1C
#endif

/* ======================================================================
 * 4. RAM LAYOUT
 *
 * All driver RAM is one block [DRV_RAM_BASE, DRV_RAM_END):
 *
 *      2 line buffers    2 x VID_LB_BYTES     256 / 192 bytes
 *      variables (4 bytes of them the buzzer's) 20 bytes
 *      keyboard frames   2 x KBD_RING          32 bytes
 *      screen            VID_ROWS x VID_COLS  558 / 414 bytes
 *      buzzer            half period            2 bytes
 *
 * The line buffers are 128 bytes apart in both modes; in mode 23 the 32
 * bytes between them hold the keyboard frames.  DRV_RAM_BASE must be a
 * multiple of 256 (the line interrupt switches between the line buffers
 * with an XOR), and at least 32 bytes of RAM must follow DRV_RAM_END
 * (they are read, never written: see video.S).
 * The symbols below are full addresses; code uses "lui reg,
 * %hi(RAM_ORG)" as the base and V(symbol) as the displacement.
 * ====================================================================== */

    .equ RAM_ORG,        0x20000000
    .equ RAM_END,        0x20000800             /* 2 KB */

    .equ DRV_RAM_BASE,   RAM_ORG

#define V(sym) ((sym) - RAM_ORG)

    .equ KBD_RING,       16                     /* ring of received frames (2 bytes each), a    */
                                                /* power of 2 <= 16; holds 15 scan codes (a key */
                                                /* press and release are 3)                     */

    .equ vid_line,       DRV_RAM_BASE           /* 2 x VID_LB_WORDS words: the line buffers     */
    .equ DRV_VARS,       vid_line + VID_LB_STRIDE + VID_LB_BYTES
    .equ vid_frames,     DRV_VARS + 0           /* word: frame counter, +1 at every VSync       */
    .equ kbd_seen,       DRV_VARS + 4           /* half: PS/2 frame in progress, one picture ago */
    .equ vid_cpos,       DRV_VARS + 6           /* byte: 4 * cursor column of the current frame */
                                                /* (DRV_VARS + 7, 1 byte: free)                 */
    .equ vid_ckey,       DRV_VARS + 8           /* half: scan line key of the cursor, or 0xFFFF */
    .equ vid_blink,      DRV_VARS + 10          /* byte: blink mask, 0 = cursor hidden          */
    .equ term_row,       DRV_VARS + 11          /* byte: cursor row    0..VID_ROWS-1            */
    .equ term_col,       DRV_VARS + 12          /* byte: cursor column 0..VID_COLS-1            */
    .equ kbd_flags,      DRV_VARS + 13          /* byte: prefix and modifier state (KF_xxx)     */
    .equ kbd_head,       DRV_VARS + 14          /* byte: 2 * frames received (the interrupt's)  */
    .equ kbd_tail,       DRV_VARS + 15          /* byte: 2 * frames fetched  (kbd_poll's)       */
    .equ snd_end,        DRV_VARS + 16          /* word: STK_CNT at the end of the tone (snd.S) */
#if VID_MODE == 31
    .equ kbd_buf,        DRV_VARS + 20          /* KBD_RING halfwords: PS/2 frames, see kbd.S   */
    .equ vid_screen,     kbd_buf + 2 * KBD_RING /* VID_ROWS x VID_COLS characters, row by row   */
#else
    .equ kbd_buf,        vid_line + VID_LB_BYTES
    .equ vid_screen,     DRV_VARS + 20
    .if 2 * KBD_RING > VID_LB_STRIDE - VID_LB_BYTES
    .error "KBD_RING: no room between the line buffers"
    .endif
#endif
    .equ DRV_RAM_END,    (vid_screen + VID_ROWS * VID_COLS + 3) & ~3
    .equ snd_half,       DRV_RAM_END - 2        /* half: buzzer half period, see snd.S (the 2   */
                                                /* bytes that align the end of the screen)      */
    .if ((VID_ROWS * VID_COLS) & 3) != 2
    .error "snd_half: no spare half word behind the screen"
    .endif
    .equ DRV_RAM_SIZE,   DRV_RAM_END - DRV_RAM_BASE

    /* kbd_flags bits */
    .equ KF_BRK,         0x01                   /* 0xF0 seen: next code is a key release        */
    .equ KF_EXT,         0x02                   /* 0xE0 seen: next code is an extended key      */
    .equ KF_LSH,         0x04                   /* left Shift is down                           */
    .equ KF_RSH,         0x08                   /* right Shift is down                          */
    .equ KF_CTRL,        0x10                   /* a Ctrl key is down                           */
    .equ KF_CAPS_BIT,    5
    .equ KF_CAPS,        0x20                   /* Caps Lock is on                              */

    /* key codes above ASCII returned by kbd_poll / kbd_key */
    .equ KEY_F1,         0x81                   /* F1..F12 = 0x81..0x8C (F7 is not decoded)     */
    .equ KEY_F2,         0x82
    .equ KEY_F3,         0x83
    .equ KEY_UP,         0xC9                   /* cursor keys: the letters I J K L with bit 7  */
    .equ KEY_LEFT,       0xCA                   /* set; term_emit ignores 0xAC..0xFF            */
    .equ KEY_DOWN,       0xCB
    .equ KEY_RIGHT,      0xCC

    .equ KBD_MAP_LEN,    0x79                   /* scan codes 0x00..0x78 are in kbd_map         */

/* ======================================================================
 * 5. CH32V003 REGISTERS  (reference manual V1.9; R16 = 16-bit register)
 * ====================================================================== */

    .equ FLASH_ALIAS,    0x08000000             /* flash as seen by the programming logic   */
    .equ FLASH_SIZE,     0x4000
    .equ FLASH_PAGE,     64

    .equ TIM2_BASE,      0x40000000
    .equ TIM1_BASE,      0x40012C00
    /* offsets, same for both timers */
    .equ TIM_CTLR1,      0x00                   /* R16 */
    .equ TIM_CTLR2,      0x04                   /* R16 */
    .equ TIM_SMCFGR,     0x08                   /* R16 */
    .equ TIM_DMAINTENR,  0x0C                   /* R16 */
    .equ TIM_INTFR,      0x10                   /* R16 */
    .equ TIM_SWEVGR,     0x14                   /* R16 */
    .equ TIM_CHCTLR1,    0x18                   /* R16 */
    .equ TIM_CHCTLR2,    0x1C                   /* R16 */
    .equ TIM_CCER,       0x20                   /* R16 */
    .equ TIM_CNT,        0x24                   /* R16 */
    .equ TIM_PSC,        0x28                   /* R16 */
    .equ TIM_ATRLR,      0x2C                   /* R16 */
    .equ TIM_CH2CVR,     0x38
    .equ TIM_CH4CVR,     0x40
    .equ TIM_BDTR,       0x44                   /* R16, TIM1 only */

    .equ TIM1_CNT,       TIM1_BASE + TIM_CNT
    .equ TIM1_INTFR,     TIM1_BASE + TIM_INTFR
    .equ TIM2_INTFR,     TIM2_BASE + TIM_INTFR
    .equ TIM2_CNT,       TIM2_BASE + TIM_CNT
    .equ TIM2_DMAINTENR, TIM2_BASE + TIM_DMAINTENR

    .equ AFIO_BASE,      0x40010000
    .equ AFIO_PCFR1,     0x04
    .equ AFIO_EXTICR,    0x08

    .equ EXTI_BASE,      0x40010400
    .equ EXTI_INTENR,    0x00
    .equ EXTI_FTENR,     0x0C
    .equ EXTI_INTFR,     EXTI_BASE + 0x14

    .equ GPIOA_BASE,     0x40010800
    .equ GPIOC_BASE,     0x40011000
    .equ GPIOD_BASE,     0x40011400
    .equ GPIO_CFGLR,     0x00
    .equ GPIO_INDR,      0x08
    .equ GPIO_OUTDR,     0x0C
    .equ GPIO_BSHR,      0x10
    .equ GPIO_BCR,       0x14
    .equ GPIOA_INDR,     GPIOA_BASE + GPIO_INDR
    .equ GPIOC_BSHR,     GPIOC_BASE + GPIO_BSHR

    .equ RCC_BASE,       0x40021000
    .equ RCC_CTLR,       0x00
    .equ RCC_CFGR0,      0x04
    .equ RCC_APB2PCENR,  0x18
    .equ RCC_APB1PCENR,  0x1C

    .equ FLASH_BASE,     0x40022000
    .equ FLASH_ACTLR,    0x00
    .equ FLASH_KEYR,     0x04
    .equ FLASH_STATR,    0x0C
    .equ FLASH_CTLR,     0x10
    .equ FLASH_ADDR,     0x14
    .equ FLASH_MODEKEYR, 0x24
    .equ FLASH_KEY1,     0x45670123
    .equ FLASH_KEY2,     0xCDEF89AB

    .equ STK_BASE,       0xE000F000             /* SysTick: 32-bit up counter               */
    .equ STK_CTLR,       0x00                   /* bit 0 count, 1 interrupt, 2 HCLK (0: /8) */
    .equ STK_SR,         0x04                   /* bit 0: compare flag, write 0 to clear    */
    .equ STK_CNT,        0x08
    .equ STK_CMP,        0x10
    .equ SND_TICK_HZ,    6000000                /* the counter runs at HCLK / 8             */

    .equ PFIC_BASE,      0xE000E000
    .equ PFIC_IENR1,     0x100                  /* interrupts 0..31  */
    .equ PFIC_IENR2,     0x104                  /* interrupts 32..63 */
    .equ PFIC_IRER1,     0x180                  /* disable, interrupts 0..31 */
    .equ PFIC_IPRIOR,    0x400                  /* one byte per interrupt */
    .equ IRQ_SYSTICK,    12
    .equ IRQ_EXTI7_0,    20
    .equ IRQ_TIM1UP,     35
    .equ IRQ_TIM2,       38

    .equ CSR_INTSYSCR,   0x804                  /* bit 0: HPE, bit 1: interrupt nesting */

/* ======================================================================
 * 6. MACROS
 * ====================================================================== */

    /* PS/2 receiver (see kbd.S): if there has been a falling edge of the
     * keyboard clock, shift the data bit into the frame being received.
     * In: t0 = RAM_ORG.  Destroys a0, a2, a3, a4, a5.  Ends at \done,
     * which must follow the macro (it falls through after an 11th edge).
     * The slot that kbd_head moves on to holds 0x800: kbd_poll sees to
     * that, to keep this short.                                          */
    .macro KBDEDGE done
    lui   a5, %hi(EXTI_INTFR)
    lw    a4, %lo(EXTI_INTFR)(a5)
    andi  a4, a4, 2                     /* line 1 = PD1                          */
    beqz  a4, \done
    sw    a4, %lo(EXTI_INTFR)(a5)       /* acknowledge                           */
    lui   a5, %hi(GPIOA_INDR)
    lw    a4, %lo(GPIOA_INDR)(a5)       /* the data line, PA2                    */
    lbu   a2, V(kbd_head)(t0)
    andi  a0, a2, 2 * KBD_RING - 2
    add   a0, a0, t0
    lhu   a3, V(kbd_buf)(a0)            /* frame so far                          */
    andi  a4, a4, 4
    slli  a4, a4, 9                     /* -> bit 11                             */
    srli  a3, a3, 1
    or    a3, a3, a4
    sh    a3, V(kbd_buf)(a0)
    andi  a3, a3, 1
    beqz  a3, \done                     /* marker not yet in bit 0               */
    addi  a2, a2, 2                     /* 11 bits are in: next slot             */
    sb    a2, V(kbd_head)(t0)
    .endm

    /* \dst = \src * VID_COLS   (\dst and \src must be different registers) */
    .macro MULCOLS dst, src
#if VID_MODE == 31
    slli  \dst, \src, 5
    sub   \dst, \dst, \src              /* 32r - r */
#else
    slli  \dst, \src, 1
    add   \dst, \dst, \src              /* 3r      */
    slli  \dst, \dst, 3                 /* 24r     */
    sub   \dst, \dst, \src              /* 24r - r */
#endif
    .endm

    /* \reg = VID_LB_STRIDE if bit 2 of \src is set, else 0 */
    .macro BUFOFFS reg, src
    andi  \reg, \src, 4
    slli  \reg, \reg, 5                 /* 4 * 32 = 128 */
    .endm

    /* \reg = \reg * VID_CHUNK  (\tmp is destroyed in mode 23) */
    .macro MULCHUNK reg, tmp
#if VID_MODE == 31
    slli  \reg, \reg, 3                 /* 8k */
#else
    slli  \tmp, \reg, 1
    add   \reg, \reg, \tmp              /* 3k */
    slli  \reg, \reg, 1                 /* 6k */
#endif
    .endm
