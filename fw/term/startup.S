/*
 * startup.S - vector table, reset code, clock setup and hardware
 *             initialisation of the RVPC terminal drivers
 *
 * Copyright (C) 2026 the rvpc-forth authors
 *
 * The peripheral settings in drv_init follow, register by register, what
 * vga_init(), kbd_init() and main() of the RVPC project do through the
 * WCH SDK (https://github.com/OLIMEX/RVPC, Copyright (c) 2024 Olimex Ltd,
 * Copyright (c) 2024 Curtis Whitley), checked against a disassembly of
 * Olimex's RVPC-RVMON.bin.  Deliberate differences: TIM2 runs without
 * prescaler (same periods, in cycles instead of 4-cycle ticks), and the
 * interrupt priorities (rvpc.inc).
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

/* ----------------------------------------------------------------------
 * Vector table at address 0.  mtvec = 0 | 3: entries are absolute handler
 * addresses, indexed by interrupt number (QingKe V2 manual, 3.2).  Entry
 * 0 is executed at reset.
 * ---------------------------------------------------------------------- */
vectors:
    j     reset
    .balign 4, 0
    .4byte 0                    /*  1                                    */
    .4byte unhandled            /*  2  NMI                               */
    .4byte unhandled            /*  3  exception (HardFault)             */
    .fill  8, 4, 0              /*  4..11  reserved                      */
#if SND_BEEP
    .4byte snd_isr              /* 12  SysTick     buzzer edges          */
#else
    .4byte unhandled            /* 12  SysTick                           */
#endif
    .4byte 0                    /* 13                                    */
    .4byte unhandled            /* 14  software interrupt                */
    .4byte 0                    /* 15                                    */
    .4byte unhandled            /* 16  WWDG                              */
    .4byte unhandled            /* 17  PVD                               */
    .4byte unhandled            /* 18  FLASH                             */
    .4byte unhandled            /* 19  RCC                               */
    .4byte kbd_isr              /* 20  EXTI7_0     PS/2 clock (video off) */
    .4byte unhandled            /* 21  AWU                               */
    .rept  7
    .4byte unhandled            /* 22..28  DMA1 channels 1..7            */
    .endr
    .4byte unhandled            /* 29  ADC                               */
    .4byte unhandled            /* 30  I2C1 event                        */
    .4byte unhandled            /* 31  I2C1 error                        */
    .4byte unhandled            /* 32  USART1                            */
    .4byte unhandled            /* 33  SPI1                              */
    .4byte unhandled            /* 34  TIM1 break                        */
    .4byte vid_frame_isr        /* 35  TIM1 update   once per frame      */
    .4byte unhandled            /* 36  TIM1 trigger                      */
    .4byte unhandled            /* 37  TIM1 capture/compare              */
    .4byte vid_line_isr         /* 38  TIM2          once per scan line  */
vectors_end:

unhandled:
    j     unhandled

/* ----------------------------------------------------------------------
 * reset - what the WCH SDK startup file does, as far as it matters here
 * ---------------------------------------------------------------------- */
reset:
    lui   sp, %hi(RAM_END)
    addi  sp, sp, %lo(RAM_END)          /* stack at the top of RAM               */
    jal   clock_init
    li    t0, 0x1880                    /* mstatus: MPP = machine, MPIE = 1, so  */
    csrw  mstatus, t0                   /* that the mret below sets MIE          */
    li    t0, 3
    csrw  CSR_INTSYSCR, t0              /* HPE on, interrupt nesting on          */
    csrw  mtvec, t0                     /* table at 0, absolute addresses, vectored */
    jal   drv_init
    lui   t0, %hi(main)
    addi  t0, t0, %lo(main)
    csrw  mepc, t0
    mret                                /* to main, interrupts enabled           */

/* ----------------------------------------------------------------------
 * clock_init - 48 MHz from the internal 24 MHz oscillator and the PLL
 *
 * in: -   out: -   clobbers: a3, a4, a5
 * At reset the CPU runs on HSI / 3 = 8 MHz (RCC_CFGR0 = 0x20).
 * ---------------------------------------------------------------------- */
clock_init:
    lui   a5, %hi(FLASH_BASE)
    li    a4, 1
    sw    a4, FLASH_ACTLR(a5)           /* 1 wait state, needed above 24 MHz     */
    lui   a5, %hi(RCC_BASE)
    sw    zero, RCC_CFGR0(a5)           /* HCLK = SYSCLK / 1, PLL source = HSI   */
    lw    a4, RCC_CTLR(a5)
    lui   a3, 0x01000                   /* PLLON (bit 24)                        */
    or    a4, a4, a3
    sw    a4, RCC_CTLR(a5)
1:  lw    a4, RCC_CTLR(a5)
    slli  a4, a4, 6                     /* PLLRDY (bit 25) into the sign bit     */
    bgez  a4, 1b
    li    a4, 2
    sw    a4, RCC_CFGR0(a5)             /* SW = PLL                              */
2:  lw    a4, RCC_CFGR0(a5)
    andi  a4, a4, 0x0C                  /* SWS                                   */
    addi  a4, a4, -8
    bnez  a4, 2b                        /* until the PLL is the system clock     */
    ret

/* ----------------------------------------------------------------------
 * drv_init - clear the driver RAM and the screen, set up pins, timers,
 *            keyboard interrupt and interrupt controller, start video
 *
 * in: -   out: -   clobbers: a0, a1, a2, a3, a4, a5, t1
 * Call once, at 48 MHz, with interrupts globally disabled (mstatus.MIE =
 * 0) and with mtvec and INTSYSCR (= 3) set up as in "reset" above.  The
 * vectors must point to kbd_isr, vid_frame_isr, vid_line_isr and (with
 * SND_BEEP) snd_isr.  Leaves PD1 (PS/2 clock, also the SWIO programming
 * pin) in its reset state: floating input, debug interface enabled.
 * ---------------------------------------------------------------------- */
drv_init:
    mv    t1, ra

    /* --- driver RAM ---------------------------------------------------- */
    lui   a5, %hi(RAM_ORG)
    addi  a4, a5, V(DRV_RAM_BASE)
    addi  a3, a5, V(DRV_RAM_END)
1:  sw    zero, 0(a4)
    addi  a4, a4, 4
    bne   a4, a3, 1b
    li    a4, 2 * KBD_RING
    sb    a4, V(kbd_head)(a5)           /* "overrun": the first kbd_poll, below, */
                                        /* empties the keyboard ring             */
    li    a4, VID_BLINK
    sb    a4, V(vid_blink)(a5)
    li    a4, -1
    sh    a4, V(vid_ckey)(a5)           /* no cursor until the first VSync       */
    jal   kbd_poll
    jal   term_cls

    /* --- clocks of the peripherals ------------------------------------- */
    lui   a5, %hi(RCC_BASE)
    lw    a4, RCC_APB2PCENR(a5)
    li    a3, 0x835                     /* AFIO, GPIOA, GPIOC, GPIOD, TIM1       */
    or    a4, a4, a3
    sw    a4, RCC_APB2PCENR(a5)
    lw    a4, RCC_APB1PCENR(a5)
    ori   a4, a4, 1                     /* TIM2                                  */
    sw    a4, RCC_APB1PCENR(a5)

    /* --- pins ------------------------------------------------------------
     * PC1 HSync : alternate function push-pull 50 MHz (0xB)
     * PC2 video : output push-pull 50 MHz (0x3), low
     * PC4 buzzer: output push-pull 50 MHz (0x3), low
     * PA1 VSync : alternate function push-pull 50 MHz (0xB)
     * PA2 PS/2 data, PD1 PS/2 clock: floating inputs (0x4, reset state)  */
    lui   a5, %hi(GPIOC_BASE)
    li    a4, 0x444343B4
    sw    a4, GPIO_CFGLR(a5)
    lui   a5, %hi(GPIOA_BASE)
    addi  a5, a5, %lo(GPIOA_BASE)
    li    a4, 0x444444B4
    sw    a4, GPIO_CFGLR(a5)

    lui   a5, %hi(AFIO_BASE)
    li    a4, 0x180                     /* TIM2 partial remap 1 (CH4 on PC1),    */
    sw    a4, AFIO_PCFR1(a5)            /* TIM1 partial remap 2 (CH2 on PA1)     */
    li    a4, 0x0C
    sw    a4, AFIO_EXTICR(a5)           /* EXTI line 1 = port D                  */
    addi  a5, a5, EXTI_BASE - AFIO_BASE
    li    a4, 2
    sw    a4, EXTI_FTENR(a5)            /* line 1: falling edge                  */
    sw    a4, EXTI_INTENR(a5)           /* line 1: interrupt enabled             */
    sw    a4, (EXTI_INTFR - EXTI_BASE)(a5)

    /* --- TIM2: HSync and line interrupt -------------------------------- */
    lui   a5, %hi(TIM2_BASE)
    li    a4, VID_TIM_PSC
    sh    a4, TIM_PSC(a5)               /* count HCLK: 1 tick = 1 cycle          */
    li    a4, VID_H_PERIOD - 1
    sh    a4, TIM_ATRLR(a5)
    li    a4, VID_H_SYNC
    sw    a4, TIM_CH4CVR(a5)
    li    a3, 0x6000
    sh    a3, TIM_CHCTLR2(a5)           /* channel 4: PWM mode 1, no preload     */
    li    a4, 0x1000
    sh    a4, TIM_CCER(a5)              /* channel 4 output on, active high      */
    li    a4, 0x70
    sh    a4, TIM_CTLR2(a5)             /* TRGO = OC4REF: one edge per line      */
    li    a2, 1
    sh    a2, TIM_SWEVGR(a5)            /* UG: load prescaler and period now     */
    sh    zero, TIM_INTFR(a5)           /* ... and forget that update            */
    sh    a2, TIM_DMAINTENR(a5)         /* update interrupt                      */

    /* --- TIM1: line counter, VSync and frame interrupt ----------------- */
    lui   a5, %hi(TIM1_BASE)
    addi  a5, a5, %lo(TIM1_BASE)
    li    a4, 0x17
    sh    a4, TIM_SMCFGR(a5)            /* external clock mode 1 on ITR1 = TIM2 TRGO */
    li    a4, VID_V_LINES - 1
    sh    a4, TIM_ATRLR(a5)
    li    a4, VID_V_SYNC
    sw    a4, TIM_CH2CVR(a5)
    sh    a3, TIM_CHCTLR1(a5)           /* channel 2: PWM mode 1, no preload     */
    li    a4, 0x0010
    sh    a4, TIM_CCER(a5)              /* channel 2 output on, active high      */
    li    a4, 0x8000
    sh    a4, TIM_BDTR(a5)              /* MOE: main output enable               */
    sh    a2, TIM_DMAINTENR(a5)         /* update interrupt                      */
    li    a4, 0x81
    sh    a4, TIM_CTLR1(a5)             /* ARPE, CEN: TIM1 waits for TIM2        */
    lui   a5, %hi(TIM2_BASE)
    sh    a4, TIM_CTLR1(a5)             /* ARPE, CEN: go                         */

    /* --- interrupt controller ------------------------------------------ */
    lui   a5, %hi(PFIC_BASE)
    .if KBD_IRQ_PRIO != 0               /* (0 is there from reset)               */
    li    a4, KBD_IRQ_PRIO
    sb    a4, (PFIC_IPRIOR + IRQ_EXTI7_0)(a5)
    .endif
    li    a4, VID_IRQ_PRIO
    sb    a4, (PFIC_IPRIOR + IRQ_TIM1UP)(a5)
    sb    a4, (PFIC_IPRIOR + IRQ_TIM2)(a5)
#if SND_BEEP
    li    a4, SND_IRQ_PRIO
    sb    a4, (PFIC_IPRIOR + IRQ_SYSTICK)(a5)
    lui   a4, %hi(1 << IRQ_SYSTICK)
    sw    a4, PFIC_IENR1(a5)            /* (it asks only while a tone is on)     */
#endif
    li    a4, (1 << (IRQ_TIM1UP - 32)) | (1 << (IRQ_TIM2 - 32))
    sw    a4, PFIC_IENR2(a5)            /* (the keyboard interrupt: video_off)   */
    jr    t1
