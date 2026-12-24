/*
 * snd.S - tones on the buzzer (PC4) from a SysTick interrupt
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
 * THE HARDWARE  (schematic RVPC Rev. B)
 *
 * PC4 drives the base of T1 (2N3904) through R8 (2k); the buzzer (an
 * electromagnetic one, 2.7 kHz) sits between +5 V, through R7 (100R),
 * and the collector, with D1 across it.  PC4 high = current through the
 * buzzer; PC4 low = none.  So the pin rests low, and a tone ends only on
 * an edge that goes down.  (Olimex's "buzz" toggles the pin with a busy
 * wait and leaves it wherever it happens to be.)
 *
 * HOW IT WORKS
 *
 * Both timers belong to the video.  SysTick is free: a 32-bit counter
 * that runs at HCLK / 8 = 6 MHz and never stops or restarts (STRE = 0) -
 * programs may read STK_CNT as a clock.  It sets a flag when the counter
 * equals STK_CMP.  For a tone that flag interrupts; the handler turns
 * the pin over and moves STK_CMP on by half a period.  When the time of
 * the tone is over and the pin is low, it switches its interrupt off.
 * The edges are placed on the counter, not on the time the handler
 * happened to run, so the pitch does not drift; and the end is a time,
 * not a number of edges, so a tone is as long as asked for (up to one
 * period longer) even if edges were left out, see below.
 *
 * With the screen on, the line interrupt has the CPU for nine tenths of
 * every scan line, and it is on the more urgent preemption level
 * (rvpc.inc): the buzzer's handler runs in what is left of a line, like
 * the foreground program, and is interrupted by the next line if it has
 * not finished.  The pin is turned over first.  An edge is therefore up to
 * one scan line late at 31 columns (28.5 us) and up to two at 23
 * columns (43 us), where less of a line is left - jitter on each edge,
 * none adding up.  With the screen off it is late by a keyboard or frame
 * interrupt at most (about 2 us).
 *
 * A handler that comes too late for the next edge as well would wait for
 * the counter to come round again, 12 minutes later, with the pin
 * perhaps high.  So the compare value is moved on until it is ahead of
 * the counter; the edges in between are left out.  That happens while
 * the flash is written (the CPU stands still for 3 ms), and in the 23
 * column build with the looped pixel routine, which leaves 15 cycles of
 * a scan line: there the handler needs several lines, and tones above
 * about 2 kHz come out lower while the screen is on.
 *
 * The handler uses ra and a0-a5 only, saved by the hardware prologue.
 * The other interrupts may interrupt it anywhere: they share no data
 * with it.  As long as no tone is on, no interrupt ever interrupts a
 * handler, as it was before there was a buzzer driver.  The pin is turned over in GPIO_OUTDR (read, change, write), which
 * also holds the video pin PC2; that is safe because PC2 is low whenever
 * this handler runs and whenever the line interrupt returns into it (it
 * changes PC2 only through GPIO_BSHR and leaves it low).
 *
 * NOT KNOWN, because it has not run on hardware yet:
 *  - Nested interrupts with the hardware prologue.  The WCH manual has
 *    them (INTSYSCR = 3: two levels), and WCH's own start-up code
 *    switches them on, but it does not say where the return address of
 *    the outer handler is kept meanwhile.  The simulator assumes that
 *    it is kept.
 *  - What the CPU does when the line interrupt asks during the prologue
 *    or epilogue of this handler.  The simulator finishes the 14 cycles
 *    first; a scan line can take that (see VID_HPOS in rvpc.inc) unless
 *    a keyboard clock edge falls on the same line.
 * ----------------------------------------------------------------------
 */

    /* snd_half is kept in units of 4 SysTick ticks (2/3 us), to fit 16
     * bits down to 12 Hz: half period = SND_HALF_HZ / frequency.          */
    .equ SND_HALF_HZ,    SND_TICK_HZ / 4 / 2
    .equ SND_MS,         SND_TICK_HZ / 1000         /* ticks in a millisecond */

/* ----------------------------------------------------------------------
 * snd_isr - SysTick interrupt (vector 12): one edge of the tone
 * ---------------------------------------------------------------------- */
snd_isr:
    lui   a4, %hi(GPIOC_BASE)           /* the edge first: there may be no time  */
    lw    a1, GPIO_OUTDR(a4)            /* for more before the next scan line    */
    xori  a1, a1, 0x10
    sw    a1, GPIO_OUTDR(a4)
    lui   a5, %hi(STK_BASE)
    sw    zero, STK_SR(a5)              /* acknowledge                           */
    lui   a3, %hi(RAM_ORG)
    lhu   a2, V(snd_half)(a3)
    lw    a0, V(snd_end)(a3)
    andi  a4, a1, 0x10
    lw    a1, STK_CMP(a5)               /* the time this edge was due            */
    slli  a2, a2, 2                     /* half period in ticks                  */
    bnez  a4, 1f                        /* the pin is high: one more at least    */
    sub   a0, a0, a1
    blez  a0, 2f                        /* low, and the time is over             */
1:  jal   snd_next                      /* (ra is saved by the hardware too)     */
    mret
2:  li    a1, 1
    sw    a1, STK_CTLR(a5)              /* interrupt off; the counter runs on    */
    mret

/* ----------------------------------------------------------------------
 * beep_start - start a tone, or stop the one that is on
 *
 * in:  a0 = half period in units of 4 SysTick ticks = SND_HALF_HZ /
 *           frequency: 1 .. 65535 (12 Hz and up), anything else = silence
 *      a1 = length in SysTick ticks = SND_MS * milliseconds: less than
 *           2^31 (almost 6 minutes); 0 or negative = silence
 * out: -   clobbers: a0, a1, a2, a3, a4, a5
 *
 * Returns at once; the tone ends by itself.  A tone that is on is cut
 * off.  Also starts SysTick, at HCLK / 8.
 * ---------------------------------------------------------------------- */
beep_start:
    lui   a5, %hi(STK_BASE)
    li    a4, 1
    sw    a4, STK_CTLR(a5)              /* counting, no interrupt                */
    lui   a3, %hi(GPIOC_BASE)
    li    a2, 0x10
    sw    a2, GPIO_BCR(a3)              /* PC4 low                               */
    beqz  a0, 1f
    srli  a2, a0, 16
    bnez  a2, 1f
    blez  a1, 1f
    lui   a3, %hi(RAM_ORG)
    sh    a0, V(snd_half)(a3)
    slli  a2, a0, 2                     /* half period in ticks                  */
    lw    a0, STK_CNT(a5)               /* now                                   */
    add   a1, a1, a0
    sw    a1, V(snd_end)(a3)
    mv    a1, a0                        /* first edge half a period from now     */
    sw    zero, STK_SR(a5)
    li    a4, 3
    sw    a4, STK_CTLR(a5)              /* interrupt on                          */
    /* Move the compare value a1 on by a2 ticks, and again until it is
     * ahead of the counter: a compare value that the counter has passed
     * when it is written sets no flag.  a5 = STK_BASE; destroys a0.     */
snd_next:
    add   a1, a1, a2
    sw    a1, STK_CMP(a5)
    lw    a0, STK_CNT(a5)
    sub   a0, a1, a0
    blez  a0, snd_next
1:  ret
