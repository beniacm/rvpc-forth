/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * ch32emu - CH32V003 bus, clock tree and peripherals: PFIC, SysTick, RCC,
 * AFIO, GPIO (with a small net model for bonded pads), EXTI, TIM1/TIM2,
 * USART1 and the flash controller.
 *
 * Everything here is driven by events scheduled against the CPU cycle
 * counter; nothing is ticked per instruction.  Register layouts follow the
 * CH32V003 Reference Manual V1.9 and the QingKe V2 manual V1.3.
 */
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <poll.h>
#include <unistd.h>
#include "emu.h"

/* ------------------------------------------------------------ logging */

void logmsg(const char *fmt, ...)
{
    if (M.opt.quiet)
        return;
    va_list ap;
    va_start(ap, fmt);
    fprintf(stderr, "ch32emu: ");
    vfprintf(stderr, fmt, ap);
    fprintf(stderr, "\n");
    va_end(ap);
}

void warn_once(int *flag, const char *fmt, ...)
{
    if (*flag || M.opt.quiet)
        return;
    *flag = 1;
    va_list ap;
    va_start(ap, fmt);
    fprintf(stderr, "ch32emu: warning: ");
    vfprintf(stderr, fmt, ap);
    fprintf(stderr, "\n");
    va_end(ap);
}

/* "log once" per register address for things we do not model */
static int seen_addr(uint32_t addr)
{
    static uint32_t seen[256];
    static int n;
    for (int i = 0; i < n; i++)
        if (seen[i] == addr)
            return 1;
    if (n < 256)
        seen[n++] = addr;
    if (M.opt.strict)
        cpu_fault("access to a register that is not modelled", addr);
    return 0;
}

/* --------------------------------------------------------- time base */

double time_ps(uint64_t cyc)
{
    return M.tb_ps + (double)(int64_t)(cyc - M.tb_cyc) * 1e12 / M.hclk;
}

double time_ms(uint64_t cyc)
{
    return time_ps(cyc) / 1e9;
}

uint64_t cycles_at_ms(double ms)
{
    double ps = ms * 1e9;
    if (ps <= M.tb_ps)
        return M.tb_cyc;
    return M.tb_cyc + (uint64_t)ceil((ps - M.tb_ps) * M.hclk / 1e12 - 1e-6);
}

uint64_t cycles_for_us(double us)
{
    double c = us * M.hclk / 1e6;
    return c < 1 ? 1 : (uint64_t)(c + 0.5);
}

/* -------------------------------------------------------------- events */

static void ev_recalc(void)
{
    uint64_t m = EV_NEVER;
    for (int i = 0; i < EV_N; i++)
        if (M.ev_when[i] < m)
            m = M.ev_when[i];
    M.ev_min = m;
    if (m < M.deadline)
        M.deadline = m;
}

void ev_set(int id, uint64_t when)
{
    M.ev_when[id] = when;
    ev_recalc();
}

/* timed events: things requested on the command line at absolute times */
struct timed { double ms; uint64_t cyc; int kind, arg; const char *sarg; int done; };
static struct timed timed[64];
static int ntimed;

static void timed_resched(void)
{
    uint64_t m = EV_NEVER;
    for (int i = 0; i < ntimed; i++)
        if (!timed[i].done && timed[i].cyc < m)
            m = timed[i].cyc;
    ev_set(EV_TIMED, m);
}

void timed_add(double ms, int kind, int arg, const char *sarg)
{
    if (ntimed >= 64) {
        fprintf(stderr, "ch32emu: too many timed requests\n");
        exit(2);
    }
    timed[ntimed++] = (struct timed){ ms, cycles_at_ms(ms), kind, arg, sarg, 0 };
    timed_resched();
}

static void timed_run(void)
{
    for (int i = 0; i < ntimed; i++)
        if (!timed[i].done && timed[i].cyc <= M.cyc) {
            timed[i].done = 1;
            timed_fire(timed[i].kind, timed[i].arg, timed[i].sarg);
        }
    timed_resched();
}

static void tim_event(int which);
static void stk_event(void);
static void utx_event(void);
static void urx_event(void);
static void flash_event(void);

/* Bring the peripherals up to date.  with_timed=0 is used from inside a
 * bus access (mid-instruction), where stop/reset/dump requests must not
 * run; those are serviced from the CPU loop only. */
static uint64_t ev_time;     /* exact time of the event being processed, or 0 */

static void events_do(int with_timed)
{
    for (;;) {
        int best = -1;
        uint64_t when = M.cyc;
        for (int i = 0; i < EV_N; i++)
            if (M.ev_when[i] <= when && (with_timed || i != EV_TIMED)) {
                when = M.ev_when[i];
                best = i;
            }
        if (best < 0)
            break;
        ev_time = when;
        switch (best) {
        case EV_TIM1: tim_event(0); break;
        case EV_TIM2: tim_event(1); break;
        case EV_STK: stk_event(); break;
        case EV_UTX: utx_event(); break;
        case EV_URX: urx_event(); break;
        case EV_FLASH: flash_event(); break;
        case EV_PS2: ps2_event(); break;
        case EV_TIMED: timed_run(); break;
        }
        ev_time = 0;
        if (M.stop)
            break;
    }
    ev_recalc();
}

void events_run(void)
{
    events_do(1);
}

void events_sync(void)
{
    events_do(0);
}

static inline void periph_sync(void)
{
    if (M.cyc >= M.ev_min)
        events_do(0);
}

/* ---------------------------------------------------------------- PFIC */

void pfic_set_line(int irq, int level)
{
    uint64_t bit = 1ull << irq;
    if (level) {
        if (!(M.irq_line & bit)) {
            /* rising edge of the request: latch it (NVIC-like, GUESS) */
            M.irq_line |= bit;
            M.irq_latch |= bit;
            /* time stamp for the latency statistics: the exact event time,
             * not the instruction boundary at which it was noticed */
            if (!M.irq_req[irq])
                M.irq_req[irq] = ev_time ? ev_time : M.cyc ? M.cyc : 1;
        }
        irq_kick();
    } else {
        M.irq_line &= ~bit;
    }
}

static uint32_t pfic_read(uint32_t off)
{
    unsigned w = (off & 0x1F) >> 2;       /* word index within a bank */
    uint64_t pend = M.irq_latch | M.irq_line;
    if (off < 0x020)                      /* ISR: enable status */
        return w < 2 ? (uint32_t)(M.irq_enable >> (32 * w)) | (w == 0 ? 0xC : 0) : 0;
    if (off < 0x040)                      /* IPR: pending status */
        return w < 2 ? (uint32_t)(pend >> (32 * w)) : 0;
    if (off == 0x040) return M.ithresdr;
    if (off == 0x048) return 0;
    if (off == 0x04C)                     /* GISR */
        return (M.depth >= 2 ? 3u : M.depth == 1 ? 1u : 0u) |
               (M.depth ? 0x100u : 0) | ((pend & M.irq_enable) ? 0x200u : 0);
    if (off == 0x050) return M.vtfidr;
    if (off == 0x060) return M.vtfaddr[0];
    if (off == 0x064) return M.vtfaddr[1];
    if (off >= 0x300 && off < 0x320)      /* IACTR */
        return w < 2 ? (uint32_t)(M.irq_active >> (32 * w)) : 0;
    if (off >= 0x400 && off < 0x400 + NIRQ) {
        uint32_t v;
        memcpy(&v, &M.iprior[off - 0x400], 4);
        return v;
    }
    if (off == 0xD10) return M.sctlr;
    return 0;
}

static int reset_request;       /* 1 = system reset requested by firmware */

static void pfic_write(uint32_t off, uint32_t val, uint32_t mask)
{
    unsigned w = (off & 0x1F) >> 2;
    uint64_t bits = w < 2 ? (uint64_t)(val & mask) << (32 * w) : 0;
    if (off >= 0x100 && off < 0x120) {            /* IENR */
        M.irq_enable |= bits;
        irq_kick();
    } else if (off >= 0x180 && off < 0x1A0) {     /* IRER */
        M.irq_enable &= ~bits;
    } else if (off >= 0x200 && off < 0x220) {     /* IPSR */
        M.irq_latch |= bits;
        irq_kick();
    } else if (off >= 0x280 && off < 0x2A0) {     /* IPRR */
        M.irq_latch &= ~bits;
    } else if (off == 0x040) {
        M.ithresdr = (M.ithresdr & ~mask) | (val & mask & 0xC0);
        irq_kick();
    } else if (off == 0x048) {                    /* CFGR: KEY3 + SYSRESET */
        if ((val >> 16) == 0xBEEF && (val & 0x80))
            reset_request = 1;
    } else if (off == 0x050) {
        M.vtfidr = (M.vtfidr & ~mask) | (val & mask);
    } else if (off == 0x060 || off == 0x064) {
        int i = (off - 0x060) / 4;
        M.vtfaddr[i] = (M.vtfaddr[i] & ~mask) | (val & mask);
    } else if (off >= 0x400 && off < 0x400 + NIRQ) {
        for (int i = 0; i < 4; i++)
            if (mask & (0xFFu << (8 * i)))
                M.iprior[off - 0x400 + i] = (val >> (8 * i)) & 0xC0;
        irq_kick();
    } else if (off == 0xD10) {
        if (val & mask & 0x80000000u)
            reset_request = 1;
        M.sctlr = (M.sctlr & ~mask) | (val & mask & 0x3E);
        if (M.sctlr & 0x0E) {
            static int w1;
            warn_once(&w1, "PFIC_SCTLR=0x%x: WFE/deep-sleep/sleep-on-exit are not modelled",
                      M.sctlr);
        }
    } else if (off < 0x040 || (off >= 0x300 && off < 0x320)) {
        /* read-only status registers */
    } else if (!seen_addr(0xE000E000 + off)) {
        logmsg("write to unmodelled PFIC register 0xE000E%03X = 0x%x", off, val);
    }
    if (reset_request)
        M.deadline = 0;
}

/* ------------------------------------------------------------- SysTick */

static struct {
    uint32_t ctlr, sr, cmp;
    uint32_t cnt;       /* value at t0 */
    uint64_t t0;
} stk;

static inline uint32_t stk_div(void) { return (stk.ctlr & 4) ? 1 : 8; }

static void stk_sync(uint64_t now)
{
    if (stk.ctlr & 1) {
        uint64_t n = (now - stk.t0) / stk_div();
        stk.cnt += (uint32_t)n;
        stk.t0 += n * stk_div();
    } else
        stk.t0 = now;
}

static void stk_irq(void)
{
    pfic_set_line(IRQ_SYSTICK, (stk.sr & 1) && (stk.ctlr & 2));
    pfic_set_line(IRQ_SW, (stk.ctlr >> 31) & 1);
}

static void stk_resched(void)
{
    if (!(stk.ctlr & 1)) {
        ev_set(EV_STK, EV_NEVER);
        return;
    }
    uint64_t ticks = (uint32_t)(stk.cmp - stk.cnt);
    if (ticks == 0)
        ticks = 0x100000000ull;
    ev_set(EV_STK, stk.t0 + ticks * stk_div());
}

static void stk_event(void)
{
    stk_sync(M.ev_when[EV_STK]);
    stk.sr |= 1;                    /* CNTIF: counted up to the compare value */
    if (stk.ctlr & 8)               /* STRE: restart from 0 */
        stk.cnt = 0;
    stk_irq();
    stk_resched();
}

static uint32_t stk_read(uint32_t off)
{
    switch (off) {
    case 0x00: return stk.ctlr;
    case 0x04: return stk.sr;
    case 0x08: stk_sync(M.cyc); return stk.cnt;
    case 0x10: return stk.cmp;
    }
    return 0;
}

static void stk_write(uint32_t off, uint32_t val, uint32_t mask)
{
    stk_sync(M.cyc);
    switch (off) {
    case 0x00: stk.ctlr = ((stk.ctlr & ~mask) | (val & mask)) & 0x8000000F; break;
    case 0x04: stk.sr &= (val | ~mask) & 1; break;      /* write 0 clears */
    case 0x08: stk.cnt = (stk.cnt & ~mask) | (val & mask); stk.t0 = M.cyc; break;
    case 0x10: stk.cmp = (stk.cmp & ~mask) | (val & mask); break;
    default:
        if (!seen_addr(0xE000F000 + off))
            logmsg("write to unmodelled SysTick register +0x%x", off);
    }
    stk_irq();
    stk_resched();
}

/* ----------------------------------------------------------------- RCC */

static struct {
    uint32_t ctlr, cfgr0, intr, ahbpcenr, apb2pcenr, apb1pcenr, rstsckr;
} rcc;

enum { CLK_AFIO, CLK_GPIOA, CLK_GPIOC, CLK_GPIOD, CLK_TIM1, CLK_TIM2,
       CLK_USART1, CLK_N };
static const char *clk_names[CLK_N] = { "AFIO", "GPIOA", "GPIOC", "GPIOD",
                                        "TIM1", "TIM2", "USART1" };

/* Is the peripheral's bus clock enabled?  On the real chip a peripheral
 * without clock ignores writes and reads as zero; firmware that forgets
 * the enable would work here but not on hardware, so we mimic that. */
static int clk_on(int which)
{
    static int warned[CLK_N];
    int on;
    switch (which) {
    case CLK_AFIO:   on = rcc.apb2pcenr & (1 << 0); break;
    case CLK_GPIOA:  on = rcc.apb2pcenr & (1 << 2); break;
    case CLK_GPIOC:  on = rcc.apb2pcenr & (1 << 4); break;
    case CLK_GPIOD:  on = rcc.apb2pcenr & (1 << 5); break;
    case CLK_TIM1:   on = rcc.apb2pcenr & (1 << 11); break;
    case CLK_USART1: on = rcc.apb2pcenr & (1 << 14); break;
    default:         on = rcc.apb1pcenr & (1 << 0); break;
    }
    if (!on)
        warn_once(&warned[which], "access to %s at pc=0x%08x while its clock is "
                  "disabled in RCC (access ignored, reads 0: assumed clock gating)", clk_names[which], M.pc);
    return on != 0;
}

static void timed_rebase(void);

void clock_changed(void)
{
    static const uint16_t hpre[16] = { 1, 2, 3, 4, 5, 6, 7, 8,
                                       2, 4, 8, 16, 32, 64, 128, 256 };
    uint32_t sws = (rcc.cfgr0 >> 2) & 3;
    uint32_t sys = sws == 2 ? 48000000u : 24000000u;   /* HSI/HSE 24 MHz, PLL x2 */
    uint32_t hclk = sys / hpre[(rcc.cfgr0 >> 4) & 15];
    if (hclk != M.hclk) {
        /* rebase the cycle<->time mapping at this instant */
        double now_ps = M.hclk ? time_ps(M.cyc) : 0;
        M.tb_ps = now_ps;
        M.tb_cyc = M.cyc;
        M.hclk = hclk;
        timed_rebase();
        ps2_start();            /* its idle wait is in cycles, too */
    }
    static int w;
    if (M.hclk > 24000000u && M.flash_latency == 0)
        warn_once(&w, "HCLK is %u Hz with zero flash wait states (FLASH_ACTLR); "
                  "the real chip needs LATENCY=1 above 24 MHz", M.hclk);
}

static void timed_rebase(void)
{
    for (int i = 0; i < ntimed; i++)
        if (!timed[i].done)
            timed[i].cyc = cycles_at_ms(timed[i].ms);
    timed_resched();
}

static uint32_t rcc_read(uint32_t off)
{
    switch (off) {
    case 0x00: {
        uint32_t v = rcc.ctlr & ~((1u << 1) | (1u << 17) | (1u << 25));
        if (v & 1) v |= 1u << 1;                /* HSIRDY */
        if (v & (1u << 24)) v |= 1u << 25;      /* PLLRDY follows PLLON */
        /* HSERDY never sets: the RVPC has no crystal (PA1/PA2 are I/O) */
        return v;
    }
    case 0x04: return rcc.cfgr0;
    case 0x08: return rcc.intr & 0x1F00;
    case 0x0C: case 0x10: return 0;
    case 0x14: return rcc.ahbpcenr;
    case 0x18: return rcc.apb2pcenr;
    case 0x1C: return rcc.apb1pcenr;
    case 0x24: return rcc.rstsckr | ((rcc.rstsckr & 1) << 1);   /* LSIRDY */
    }
    return 0;
}

static void tim_reset_one(int which);
static void usart_reset(void);
static void gpio_reset_port(int port);
static void afio_reset(void);

static void rcc_write(uint32_t off, uint32_t val, uint32_t mask)
{
    uint32_t v;
    switch (off) {
    case 0x00:
        rcc.ctlr = (rcc.ctlr & ~mask) | (val & mask & 0x010D00F9) | (rcc.ctlr & 0xFF00);
        if (rcc.ctlr & (1u << 16)) {
            static int w;
            warn_once(&w, "HSEON set, but no crystal is modelled: HSERDY stays 0");
        }
        break;
    case 0x04:
        v = (rcc.cfgr0 & ~mask) | (val & mask);
        v &= 0x0701F8F3;
        /* SWS follows SW when the requested source is ready */
        {
            uint32_t sw = v & 3, sws = (rcc.cfgr0 >> 2) & 3;
            if (sw == 0 || (sw == 2 && (rcc.ctlr & (1u << 24))))
                sws = sw;
            else {
                static int w;
                warn_once(&w, "RCC: system clock switch to source %u refused "
                          "(source not ready)", sw);
            }
            rcc.cfgr0 = v | (sws << 2);
        }
        clock_changed();
        break;
    case 0x08:
        rcc.intr = (rcc.intr & ~mask) | (val & mask);
        break;
    case 0x0C:      /* APB2PRSTR: setting a bit resets that peripheral */
        v = val & mask;
        if (v & (1 << 0)) afio_reset();
        if (v & (1 << 2)) gpio_reset_port(PORT_A);
        if (v & (1 << 4)) gpio_reset_port(PORT_C);
        if (v & (1 << 5)) gpio_reset_port(PORT_D);
        if (v & (1 << 11)) tim_reset_one(0);
        if (v & (1 << 14)) usart_reset();
        break;
    case 0x10:      /* APB1PRSTR */
        if (val & mask & 1) tim_reset_one(1);
        break;
    case 0x14: rcc.ahbpcenr = (rcc.ahbpcenr & ~mask) | (val & mask); break;
    case 0x18: rcc.apb2pcenr = (rcc.apb2pcenr & ~mask) | (val & mask); break;
    case 0x1C: rcc.apb1pcenr = (rcc.apb1pcenr & ~mask) | (val & mask); break;
    case 0x24:
        rcc.rstsckr = (rcc.rstsckr & ~1u) | (val & mask & 1) | (rcc.rstsckr & 0xFC000000);
        if (val & mask & (1u << 24))
            rcc.rstsckr &= ~0xFC000000u;        /* RMVF clears the reset flags */
        break;
    default:
        if (!seen_addr(0x40021000 + off))
            logmsg("write to unmodelled RCC register +0x%x", off);
    }
}

/* -------------------------------------------------------- GPIO and nets */

/* A net is one electrical node: one or more pads bonded to the same
 * package pin, plus whatever the board attaches to it. */
#define NPADS 24
struct net {
    uint8_t pads[4];
    uint8_t npads;
    int8_t ext;         /* external driver: -1 hi-Z, 0 low, 1 high */
    uint8_t pullup;     /* board pull-up */
    uint8_t level;
    uint8_t warned;
    char name[20];
};
static struct net nets[NPADS];
static int nnets;
static uint8_t pad_net_tab[NPADS];

static struct { uint32_t cfglr, outdr, lckr; } gpio[3];
static struct { uint32_t pcfr1, exticr; } afio;
static struct { uint32_t intenr, evenr, rtenr, ftenr, intfr; } exti;

static const char port_letter[3] = { 'A', 'C', 'D' };

const char *pad_name(int pad)
{
    static char buf[4][8];
    static int i;
    char *b = buf[i++ & 3];
    snprintf(b, 8, "P%c%d", port_letter[pad >> 3], pad & 7);
    return b;
}

int pad_parse(const char *s)
{
    if ((s[0] != 'P' && s[0] != 'p') || !s[1] || s[2] < '0' || s[2] > '7' || s[3])
        return -1;
    int port;
    switch (s[1] | 0x20) {
    case 'a': port = PORT_A; break;
    case 'c': port = PORT_C; break;
    case 'd': port = PORT_D; break;
    default: return -1;
    }
    return PAD(port, s[2] - '0');
}

int pad_net(int pad) { return pad_net_tab[pad]; }
const char *net_name(int net) { return nets[net].name; }
int net_level(int pad) { return nets[pad_net_tab[pad]].level; }

static void nets_build(void)
{
    /* CH32V003J4M6 (SOP-8): pin 1 = PD6+PA1, pin 8 = PD1+PD4+PD5 */
    static const uint8_t bond1[] = { PAD(PORT_A, 1), PAD(PORT_D, 6) };
    static const uint8_t bond8[] = { PAD(PORT_D, 1), PAD(PORT_D, 4), PAD(PORT_D, 5) };
    nnets = 0;
    memset(pad_net_tab, 0xFF, sizeof pad_net_tab);
    if (M.opt.package_j4m6) {
        struct net *n = &nets[nnets];
        memset(n, 0, sizeof *n);
        memcpy(n->pads, bond1, 2); n->npads = 2; n->ext = -1;
        strcpy(n->name, "PA1/PD6");
        pad_net_tab[bond1[0]] = pad_net_tab[bond1[1]] = nnets++;
        n = &nets[nnets];
        memset(n, 0, sizeof *n);
        memcpy(n->pads, bond8, 3); n->npads = 3; n->ext = -1;
        strcpy(n->name, "PD1/PD4/PD5");
        pad_net_tab[bond8[0]] = pad_net_tab[bond8[1]] = pad_net_tab[bond8[2]] = nnets++;
    }
    for (int p = 0; p < NPADS; p++)
        if (pad_net_tab[p] == 0xFF) {
            struct net *n = &nets[nnets];
            memset(n, 0, sizeof *n);
            n->pads[0] = p; n->npads = 1; n->ext = -1;
            strcpy(n->name, pad_name(p));
            pad_net_tab[p] = nnets++;
        }
}

/* ---- alternate-function outputs ---- */

struct tim;
static int tim_out_level(int which, int ch, int *enabled);
static int usart_tx_level(int *enabled);

/* pad of TIMx_CHy and USART1_TX for each remap setting (RM Tables 7-8..10) */
static const uint8_t tim1_ch_pad[4][4] = {
    { PAD(PORT_D, 2), PAD(PORT_C, 6), PAD(PORT_D, 2), PAD(PORT_C, 4) },
    { PAD(PORT_A, 1), PAD(PORT_C, 7), PAD(PORT_A, 1), PAD(PORT_C, 7) },
    { PAD(PORT_C, 3), PAD(PORT_C, 0), PAD(PORT_C, 3), PAD(PORT_C, 5) },
    { PAD(PORT_C, 4), PAD(PORT_D, 3), PAD(PORT_C, 4), PAD(PORT_D, 4) } };
static const uint8_t tim2_ch_pad[4][4] = {
    { PAD(PORT_D, 4), PAD(PORT_C, 5), PAD(PORT_C, 1), PAD(PORT_C, 1) },
    { PAD(PORT_D, 3), PAD(PORT_C, 2), PAD(PORT_D, 3), PAD(PORT_C, 7) },
    { PAD(PORT_C, 0), PAD(PORT_D, 2), PAD(PORT_C, 0), PAD(PORT_D, 6) },
    { PAD(PORT_D, 7), PAD(PORT_C, 1), PAD(PORT_D, 7), PAD(PORT_D, 5) } };
static const uint8_t usart_tx_pad[4] = {
    PAD(PORT_D, 5), PAD(PORT_D, 0), PAD(PORT_D, 6), PAD(PORT_C, 0) };

static int tim_ch_to_pad(int which, int ch)
{
    if (which == 0)
        return tim1_ch_pad[ch][(afio.pcfr1 >> 6) & 3];
    return tim2_ch_pad[ch][(afio.pcfr1 >> 8) & 3];
}

static int usart_tx_to_pad(void)
{
    return usart_tx_pad[(((afio.pcfr1 >> 21) & 1) << 1) | ((afio.pcfr1 >> 2) & 1)];
}

/* Level an alternate-function output pad is driven to. */
static int af_level(int pad)
{
    int en, lvl;
    if (usart_tx_to_pad() == pad) {
        lvl = usart_tx_level(&en);
        if (en)
            return lvl;
    }
    for (int t = 0; t < 2; t++)
        for (int ch = 0; ch < 4; ch++)
            if (tim_ch_to_pad(t, ch) == pad) {
                lvl = tim_out_level(t, ch, &en);
                if (en)
                    return lvl;
            }
    return 0;
}

static void exti_irq(void)
{
    pfic_set_line(IRQ_EXTI7_0, (exti.intfr & exti.intenr & 0xFF) != 0);
}

static void exti_pad_edge(int pad, int level)
{
    static const uint8_t portcode[3] = { 0, 2, 3 };   /* EXTICR: 00=PA 10=PC 11=PD */
    int pin = pad & 7;
    if (((afio.exticr >> (2 * pin)) & 3) != portcode[pad >> 3])
        return;
    uint32_t bit = 1u << pin;
    if ((level && (exti.rtenr & bit)) || (!level && (exti.ftenr & bit))) {
        exti.intfr |= bit;
        exti_irq();
    }
}

/* Recompute the level of a net at time t and tell everyone who cares. */
static void net_resolve(int ni, uint64_t t)
{
    struct net *n = &nets[ni];
    int lo = 0, hi = 0, pull = -1;
    for (int i = 0; i < n->npads; i++) {
        int pad = n->pads[i], port = pad >> 3, pin = pad & 7;
        unsigned nib = (gpio[port].cfglr >> (4 * pin)) & 15;
        unsigned mode = nib & 3, cnf = nib >> 2;
        if (mode) {
            int v = (cnf & 2) ? af_level(pad) : (int)((gpio[port].outdr >> pin) & 1);
            if (cnf & 1) {              /* open drain */
                if (!v) lo = 1;
            } else if (v)
                hi = 1;
            else
                lo = 1;
        } else if (cnf == 2)
            pull = (gpio[port].outdr >> pin) & 1;
    }
    if (n->ext == 0) lo = 1;
    if (n->ext == 1) hi = 1;
    if (lo && hi && !n->warned) {
        n->warned = 1;
        logmsg("contention on pin %s at %.3f ms: driven high and low at the same time "
               "(pc=0x%08x)", n->name, time_ms(t), M.pc);
    }
    int level = lo ? 0 : hi ? 1 : pull >= 0 ? pull : n->pullup;
    if (level != n->level) {
        n->level = level;
        for (int i = 0; i < n->npads; i++)
            exti_pad_edge(n->pads[i], level);
        board_net_change(ni, level, t);
    }
}

void gpio_af_changed(int pad, uint64_t t)
{
    net_resolve(pad_net_tab[pad], t);
}

void net_set_ext(int pad, int drive, uint64_t t)
{
    nets[pad_net_tab[pad]].ext = (int8_t)drive;
    net_resolve(pad_net_tab[pad], t);
}

void net_set_pullup(int pad)
{
    nets[pad_net_tab[pad]].pullup = 1;
    net_resolve(pad_net_tab[pad], M.cyc);
}

static void nets_resolve_all(void)
{
    for (int i = 0; i < nnets; i++)
        net_resolve(i, M.cyc);
}

static void gpio_reset_port(int port)
{
    gpio[port].cfglr = 0x44444444;
    gpio[port].outdr = 0;
    gpio[port].lckr = 0;
    for (int pin = 0; pin < 8; pin++)
        net_resolve(pad_net_tab[PAD(port, pin)], M.cyc);
}

static uint32_t gpio_read(int port, uint32_t off)
{
    switch (off) {
    case 0x00: return gpio[port].cfglr;
    case 0x08: {
        uint32_t v = 0;
        for (int pin = 0; pin < 8; pin++) {
            unsigned nib = (gpio[port].cfglr >> (4 * pin)) & 15;
            if (nib == 0)
                continue;       /* analog input: digital path off */
            v |= (uint32_t)nets[pad_net_tab[PAD(port, pin)]].level << pin;
        }
        return v;
    }
    case 0x0C: return gpio[port].outdr;
    case 0x18: return gpio[port].lckr;
    }
    return 0;
}

static void gpio_set_out(int port, uint32_t nv)
{
    uint32_t ch = (gpio[port].outdr ^ nv) & 0xFF;
    gpio[port].outdr = nv & 0xFF;
    while (ch) {
        int pin = __builtin_ctz(ch);
        ch &= ch - 1;
        net_resolve(pad_net_tab[PAD(port, pin)], M.cyc);
    }
}

static void gpio_write(int port, uint32_t off, uint32_t val, uint32_t mask)
{
    val &= mask;
    switch (off) {
    case 0x00: {
        uint32_t old = gpio[port].cfglr;
        gpio[port].cfglr = (old & ~mask) | val;
        uint32_t ch = old ^ gpio[port].cfglr;
        for (int pin = 0; pin < 8; pin++)
            if (ch & (15u << (4 * pin)))
                net_resolve(pad_net_tab[PAD(port, pin)], M.cyc);
        break;
    }
    case 0x0C: gpio_set_out(port, (gpio[port].outdr & ~mask) | val); break;
    /* BSHR: reference manual 7.3.1.4 - "If both BR and BS bits are set, the BS bit takes effect". */
    case 0x10: gpio_set_out(port, (gpio[port].outdr & ~(val >> 16)) | (val & 0xFF)); break;
    case 0x14: gpio_set_out(port, gpio[port].outdr & ~val); break;
    case 0x18: gpio[port].lckr = (gpio[port].lckr & ~mask) | val; break;
    default:
        if (!seen_addr(0x40010800 + port * 0x400 + off))
            logmsg("write to unmodelled GPIO%c register +0x%x", port_letter[port], off);
    }
}

static void afio_reset(void)
{
    afio.pcfr1 = 0;
    afio.exticr = 0;
    nets_resolve_all();
}

static void afio_write(uint32_t off, uint32_t val, uint32_t mask)
{
    switch (off) {
    case 0x04:
        afio.pcfr1 = (afio.pcfr1 & ~mask) | (val & mask);
        nets_resolve_all();
        break;
    case 0x08:
        afio.exticr = (afio.exticr & ~mask) | (val & mask & 0xFFFF);
        break;
    default:
        if (!seen_addr(0x40010000 + off))
            logmsg("write to unmodelled AFIO register +0x%x", off);
    }
}

static uint32_t exti_read(uint32_t off)
{
    switch (off) {
    case 0x00: return exti.intenr;
    case 0x04: return exti.evenr;
    case 0x08: return exti.rtenr;
    case 0x0C: return exti.ftenr;
    case 0x14: return exti.intfr;
    }
    return 0;
}

static void exti_write(uint32_t off, uint32_t val, uint32_t mask)
{
    val &= mask;
    switch (off) {
    case 0x00: exti.intenr = ((exti.intenr & ~mask) | val) & 0x3FF; break;
    case 0x04: exti.evenr = ((exti.evenr & ~mask) | val) & 0x3FF; break;
    case 0x08: exti.rtenr = ((exti.rtenr & ~mask) | val) & 0x3FF; break;
    case 0x0C: exti.ftenr = ((exti.ftenr & ~mask) | val) & 0x3FF; break;
    case 0x10: exti.intfr |= val & 0x3FF; break;          /* software trigger */
    case 0x14: exti.intfr &= ~val; break;                 /* write 1 to clear */
    }
    exti_irq();
}

/* -------------------------------------------------------------- timers */

/* Edge-aligned up-counting timers with prescaler, auto-reload, four
 * compare channels (frozen/active/inactive/toggle/forced/PWM1/PWM2), update
 * and compare interrupts, TRGO, and slave "external clock mode 1" fed from
 * the other timer's TRGO.  Not modelled: down/centre counting, input
 * capture, encoder/reset/gated/trigger slave modes, complementary outputs,
 * dead time, break, DMA. */
struct tim {
    uint16_t ctlr1, ctlr2, smcfgr, dmaintenr, intfr, chctlr[2], ccer, bdtr, rptcr;
    uint16_t psc, psc_act, arr, arr_act, ccr[4], ccr_act[4];
    uint32_t cnt;           /* counter at t0 */
    uint64_t t0;            /* cycle of the tick boundary at which cnt was valid */
    uint32_t psc_cnt;       /* prescaler phase in external clock mode */
    uint8_t rep_cnt;
    uint8_t ocref[4], out[4];
    uint8_t trgo;
};
static struct tim tims[2];      /* [0] = TIM1, [1] = TIM2 */

#define CEN  0x0001
#define UDIS 0x0002
#define URS  0x0004
#define OPM  0x0008
#define ARPE 0x0080

static inline int tim_is_adv(int w) { return w == 0; }
static inline int tim_sms(const struct tim *T) { return T->smcfgr & 7; }
static inline int tim_internal(const struct tim *T)
{
    return (T->ctlr1 & CEN) && tim_sms(T) != 7;
}
static inline unsigned tim_ocm(const struct tim *T, int ch)
{
    return (T->chctlr[ch >> 1] >> ((ch & 1) * 8 + 4)) & 7;
}
static inline unsigned tim_ocpe(const struct tim *T, int ch)
{
    return (T->chctlr[ch >> 1] >> ((ch & 1) * 8 + 3)) & 1;
}

static void tim_irq(int w)
{
    struct tim *T = &tims[w];
    unsigned f = T->intfr & T->dmaintenr;
    if (tim_is_adv(w)) {
        pfic_set_line(IRQ_TIM1_UP, f & 0x01);
        pfic_set_line(IRQ_TIM1_CC, (f & 0x1E) != 0);
        pfic_set_line(IRQ_TIM1_TRG, (f & 0x60) != 0);
        pfic_set_line(IRQ_TIM1_BRK, (f & 0x80) != 0);
    } else
        pfic_set_line(IRQ_TIM2, (f & 0x5F) != 0);
}

static int tim_out_level(int w, int ch, int *enabled)
{
    struct tim *T = &tims[w];
    int en = (T->ccer >> (4 * ch)) & 1;
    if (tim_is_adv(w) && !(T->bdtr & 0x8000))       /* MOE */
        en = 0;
    *enabled = en;
    return T->out[ch];
}

static void tim_sync(int w, uint64_t now)
{
    struct tim *T = &tims[w];
    if (tim_internal(T)) {
        uint64_t per = (uint64_t)T->psc_act + 1;
        uint64_t n = (now - T->t0) / per;
        T->cnt += (uint32_t)n;
        T->t0 += n * per;
    } else
        T->t0 = now;
}

static void tim_ext_tick(int w, uint64_t t);

static void tim_trgo_edge(int w, int level, uint64_t t)
{
    struct tim *T = &tims[w];
    if (level && !T->trgo) {
        /* TIM1 listens to TIM2 on ITR1 (TS=001), TIM2 to TIM1 on ITR0 */
        int o = !w;
        struct tim *S = &tims[o];
        unsigned ts = (S->smcfgr >> 4) & 7;
        if (tim_sms(S) == 7 && ts == (o == 0 ? 1u : 0u))
            tim_ext_tick(o, t);
    }
    T->trgo = level;
}

/* Re-evaluate OCxREF, pins and TRGO from the current counter value. */
static void tim_outputs(int w, uint64_t t)
{
    struct tim *T = &tims[w];
    for (int ch = 0; ch < 4; ch++) {
        switch (tim_ocm(T, ch)) {
        case 4: T->ocref[ch] = 0; break;
        case 5: T->ocref[ch] = 1; break;
        case 6: T->ocref[ch] = T->cnt < T->ccr_act[ch]; break;      /* PWM1 */
        case 7: T->ocref[ch] = !(T->cnt < T->ccr_act[ch]); break;   /* PWM2 */
        }
        int en;
        (void)tim_out_level(w, ch, &en);
        int pol = (T->ccer >> (4 * ch + 1)) & 1;
        int out = en ? (T->ocref[ch] ^ pol) : 0;
        if (out != T->out[ch]) {
            T->out[ch] = out;
            gpio_af_changed(tim_ch_to_pad(w, ch), t);
        }
    }
    unsigned mms = (T->ctlr2 >> 4) & 7;
    if (mms >= 4)
        tim_trgo_edge(w, T->ocref[mms - 4], t);
}

static void tim_match(int w, int ch, uint64_t t)
{
    struct tim *T = &tims[w];
    T->intfr |= 2u << ch;
    switch (tim_ocm(T, ch)) {
    case 1: T->ocref[ch] = 1; break;
    case 2: T->ocref[ch] = 0; break;
    case 3: T->ocref[ch] ^= 1; break;
    }
    if (ch == 0 && ((T->ctlr2 >> 4) & 7) == 3) {    /* TRGO = compare pulse */
        tim_trgo_edge(w, 1, t);
        tim_trgo_edge(w, 0, t);
    }
}

/* Update event: transfer preload registers, set UIF, pulse TRGO. */
static void tim_update(int w, uint64_t t, int from_ug)
{
    struct tim *T = &tims[w];
    if (T->ctlr1 & UDIS)
        return;
    T->psc_act = T->psc;
    T->arr_act = T->arr;
    for (int ch = 0; ch < 4; ch++)
        T->ccr_act[ch] = T->ccr[ch];
    T->rep_cnt = T->rptcr & 0xFF;
    if (!(from_ug && (T->ctlr1 & URS)))
        T->intfr |= 1;
    if (((T->ctlr2 >> 4) & 7) == 2) {
        tim_trgo_edge(w, 1, t);
        tim_trgo_edge(w, 0, t);
    }
}

static void tim_overflow(int w, uint64_t t)
{
    struct tim *T = &tims[w];
    T->cnt = 0;
    T->t0 = t;
    if (tim_is_adv(w) && T->rep_cnt) {
        T->rep_cnt--;
    } else
        tim_update(w, t, 0);
    if (T->ctlr1 & OPM)
        T->ctlr1 &= ~CEN;
    for (int ch = 0; ch < 4; ch++)
        if (T->ccr_act[ch] == 0)
            tim_match(w, ch, t);
    tim_outputs(w, t);
    tim_irq(w);
}

static void tim_resched(int w)
{
    struct tim *T = &tims[w];
    if (!tim_internal(T)) {
        ev_set(EV_TIM1 + w, EV_NEVER);
        return;
    }
    uint64_t per = (uint64_t)T->psc_act + 1;
    uint32_t top = T->cnt <= T->arr_act ? T->arr_act : 0xFFFF;
    uint64_t next = T->t0 + (uint64_t)(top - T->cnt + 1) * per;
    for (int ch = 0; ch < 4; ch++)
        if (T->ccr_act[ch] > T->cnt && T->ccr_act[ch] <= top) {
            uint64_t m = T->t0 + (uint64_t)(T->ccr_act[ch] - T->cnt) * per;
            if (m < next)
                next = m;
        }
    ev_set(EV_TIM1 + w, next);
}

static void tim_event(int w)
{
    struct tim *T = &tims[w];
    uint64_t t = M.ev_when[EV_TIM1 + w];
    uint32_t top = T->cnt <= T->arr_act ? T->arr_act : 0xFFFF;
    tim_sync(w, t);
    if (T->cnt > top) {
        tim_overflow(w, t);
    } else {
        for (int ch = 0; ch < 4; ch++)
            if (T->ccr_act[ch] == T->cnt)
                tim_match(w, ch, t);
        tim_outputs(w, t);
        tim_irq(w);
    }
    tim_resched(w);
}

/* One rising edge on the slave's external clock input. */
static void tim_ext_tick(int w, uint64_t t)
{
    struct tim *T = &tims[w];
    if (!(T->ctlr1 & CEN))
        return;
    if (T->psc_cnt < T->psc_act) {
        T->psc_cnt++;
        return;
    }
    T->psc_cnt = 0;
    uint32_t top = T->cnt <= T->arr_act ? T->arr_act : 0xFFFF;
    T->cnt++;
    if (T->cnt > top) {
        tim_overflow(w, t);
        return;
    }
    for (int ch = 0; ch < 4; ch++)
        if (T->ccr_act[ch] == T->cnt)
            tim_match(w, ch, t);
    tim_outputs(w, t);
    tim_irq(w);
}

static void tim_reset_one(int w)
{
    struct tim *T = &tims[w];
    memset(T, 0, sizeof *T);
    T->arr = T->arr_act = 0xFFFF;
    T->t0 = M.cyc;
    ev_set(EV_TIM1 + w, EV_NEVER);
    tim_irq(w);
    for (int ch = 0; ch < 4; ch++)
        gpio_af_changed(tim_ch_to_pad(w, ch), M.cyc);
}

static uint32_t tim_read(int w, uint32_t off)
{
    struct tim *T = &tims[w];
    switch (off) {
    case 0x00: return T->ctlr1;
    case 0x04: return T->ctlr2;
    case 0x08: return T->smcfgr;
    case 0x0C: return T->dmaintenr;
    case 0x10: return T->intfr;
    case 0x18: return T->chctlr[0];
    case 0x1C: return T->chctlr[1];
    case 0x20: return T->ccer;
    case 0x24: tim_sync(w, M.cyc); return T->cnt & 0xFFFF;
    case 0x28: return T->psc;
    case 0x2C: return T->arr;
    case 0x30: return T->rptcr;
    case 0x34: case 0x38: case 0x3C: case 0x40: return T->ccr[(off - 0x34) / 4];
    case 0x44: return T->bdtr;
    }
    return 0;
}

static void tim_write(int w, uint32_t off, uint32_t val, uint32_t mask)
{
    struct tim *T = &tims[w];
    uint16_t v16;
    static int warn_mode[2], warn_cap[2], warn_sms[2];

    tim_sync(w, M.cyc);
#define MERGE(old) (uint16_t)((((uint32_t)(old)) & ~mask) | (val & mask))
    switch (off) {
    case 0x00:
        v16 = MERGE(T->ctlr1);
        if ((v16 & CEN) && !(T->ctlr1 & CEN))
            T->t0 = M.cyc;
        T->ctlr1 = v16;
        if (v16 & 0x0070)
            warn_once(&warn_mode[w], "TIM%d: down/centre-aligned counting is not "
                      "modelled (CTLR1=0x%x)", w + 1, v16);
        if (!(T->ctlr1 & ARPE))
            T->arr_act = T->arr;
        break;
    case 0x04: T->ctlr2 = MERGE(T->ctlr2); break;
    case 0x08:
        T->smcfgr = MERGE(T->smcfgr);
        if (tim_sms(T) != 0 && tim_sms(T) != 7)
            warn_once(&warn_sms[w], "TIM%d: slave mode %d is not modelled (only external "
                      "clock mode 1)", w + 1, tim_sms(T));
        T->t0 = M.cyc;
        break;
    case 0x0C: T->dmaintenr = MERGE(T->dmaintenr); break;
    case 0x10: T->intfr &= (uint16_t)(val | ~mask); break;      /* rc_w0 */
    case 0x14:                                                  /* SWEVGR */
        if (val & mask & 1) {       /* UG: re-initialise counter and prescaler */
            T->cnt = 0;
            T->psc_cnt = 0;
            T->t0 = M.cyc;
            tim_update(w, M.cyc, 1);
        }
        if (val & mask & 0x1E)
            T->intfr |= val & mask & 0x1E;
        break;
    case 0x18: case 0x1C:
        v16 = MERGE(T->chctlr[(off - 0x18) / 4]);
        T->chctlr[(off - 0x18) / 4] = v16;
        if (v16 & 0x0303)
            warn_once(&warn_cap[w], "TIM%d: input capture is not modelled", w + 1);
        for (int ch = 0; ch < 4; ch++)
            if (!tim_ocpe(T, ch))
                T->ccr_act[ch] = T->ccr[ch];
        break;
    case 0x20: T->ccer = MERGE(T->ccer); break;
    case 0x24: T->cnt = MERGE(T->cnt); T->t0 = M.cyc; T->psc_cnt = 0; break;
    case 0x28: T->psc = MERGE(T->psc); break;       /* takes effect at update */
    case 0x2C:
        T->arr = MERGE(T->arr);
        if (!(T->ctlr1 & ARPE))
            T->arr_act = T->arr;
        break;
    case 0x30: T->rptcr = MERGE(T->rptcr); break;
    case 0x34: case 0x38: case 0x3C: case 0x40: {
        int ch = (off - 0x34) / 4;
        T->ccr[ch] = MERGE(T->ccr[ch]);
        if (!tim_ocpe(T, ch))
            T->ccr_act[ch] = T->ccr[ch];
        break;
    }
    case 0x44: T->bdtr = MERGE(T->bdtr); break;
    default:
        if (!seen_addr((w ? 0x40000000u : 0x40012C00u) + off))
            logmsg("write to unmodelled TIM%d register +0x%x = 0x%x", w + 1, off, val);
    }
#undef MERGE
    tim_outputs(w, M.cyc);
    tim_irq(w);
    tim_resched(w);
}

/* --------------------------------------------------------------- USART */

static struct {
    uint32_t statr, brr, ctlr1, ctlr2, ctlr3, gpr;
    uint8_t rdr, tdr, tsr;
    int tdr_full, tx_busy;
    int sr_read_with_err;       /* STATR was read while an error flag was set */
    uint64_t tx_done, last_rx;
} us;

#define US_ORE  0x08
#define US_IDLE 0x10
#define US_RXNE 0x20
#define US_TC   0x40
#define US_TXE  0x80
#define US_UE   0x2000
#define US_TE   0x0008
#define US_RE   0x0004

double uart_idle_us = 200.0;    /* TX must have been quiet this long before input */
double uart_char_ms = 0;        /* >0: fixed pacing, like a pasting terminal */
unsigned long uart_tx_count, uart_rx_count, uart_overruns;

struct useg { double ms; uint8_t *data; size_t len, pos; };
static struct useg usegs[64];
static int nusegs, useg_cur;
static int uart_stdin, stdin_eof;
static uint64_t stdin_next_check;
static int stdin_idle_checks;

void uart_set_stdin(int on) { uart_stdin = on; }

void uart_script_add(double not_before_ms, const char *bytes, size_t n)
{
    if (nusegs >= 64) {
        fprintf(stderr, "ch32emu: too many --uart-in segments\n");
        exit(2);
    }
    struct useg *s = &usegs[nusegs++];
    s->ms = not_before_ms;
    s->data = malloc(n ? n : 1);
    memcpy(s->data, bytes, n);
    s->len = n;
    s->pos = 0;
}

int uart_script_pending(void)
{
    while (useg_cur < nusegs && usegs[useg_cur].pos >= usegs[useg_cur].len)
        useg_cur++;
    return useg_cur < nusegs;
}

static uint64_t usart_frame_cycles(void)
{
    unsigned bits = 1 + ((us.ctlr1 & 0x1000) ? 9 : 8) + 1;
    if (((us.ctlr2 >> 12) & 3) == 2)
        bits++;                         /* two stop bits */
    uint32_t brr = us.brr ? us.brr : 1;
    return (uint64_t)bits * brr;        /* baud = HCLK / BRR */
}

static void usart_irq(void)
{
    uint32_t s = us.statr, c = us.ctlr1;
    int lvl = ((s & US_TXE) && (c & 0x80)) || ((s & US_TC) && (c & 0x40)) ||
              ((s & (US_RXNE | US_ORE)) && (c & 0x20)) || ((s & US_IDLE) && (c & 0x10));
    pfic_set_line(IRQ_USART1, lvl && (c & US_UE));
}

static int usart_tx_level(int *enabled)
{
    *enabled = (us.ctlr1 & US_UE) && (us.ctlr1 & US_TE);
    return 1;       /* byte-level model: the line is shown idle (high) */
}

static void uart_rx_service(int polled);

static void usart_tx_start(uint8_t b)
{
    us.tsr = b;
    us.tx_busy = 1;
    us.statr &= ~US_TC;
    us.tx_done = M.cyc + usart_frame_cycles();
    ev_set(EV_UTX, us.tx_done);
}

static void utx_event(void)
{
    /* frame complete: the byte has left the chip */
    host_uart_tx(us.tsr);
    uart_tx_count++;
    us.tx_busy = 0;
    us.tx_done = M.ev_when[EV_UTX];
    ev_set(EV_UTX, EV_NEVER);
    if (us.tdr_full) {
        us.tdr_full = 0;
        us.statr |= US_TXE;
        uint64_t save = M.cyc;      /* next frame follows back to back */
        M.cyc = us.tx_done;
        usart_tx_start(us.tdr);
        M.cyc = save;
    } else
        us.statr |= US_TC;
    usart_irq();
    uart_rx_service(0);
}

/* Let bytes that are still in the transmitter leave the chip.  Used when
 * the simulation ends on an ebreak, so that the last line of a test
 * program is not cut off. */
void uart_drain(void)
{
    if (us.tx_busy) {
        host_uart_tx(us.tsr);
        uart_tx_count++;
        us.tx_busy = 0;
    }
    if (us.tdr_full) {
        host_uart_tx(us.tdr);
        uart_tx_count++;
        us.tdr_full = 0;
    }
}

static void stdin_fill(void)
{
    static uint8_t buf[256];
    static struct useg *seg;
    if (!uart_stdin || stdin_eof || M.cyc < stdin_next_check)
        return;
    stdin_next_check = M.cyc + cycles_for_us(1000);
    struct pollfd pfd = { .fd = 0, .events = POLLIN };
    /* after a while of nothing, wait a little so we do not spin the host */
    int r = poll(&pfd, 1, stdin_idle_checks > 20 ? 5 : 0);
    if (r <= 0) {
        stdin_idle_checks++;
        return;
    }
    stdin_idle_checks = 0;
    ssize_t n = read(0, buf, sizeof buf);
    if (n <= 0) {
        stdin_eof = 1;
        timed_add(time_ms(M.cyc) + 100.0, TE_STOP, 0, "end of stdin");
        return;
    }
    for (ssize_t i = 0; i < n; i++)
        if (buf[i] == '\n')
            buf[i] = '\r';              /* terminals send CR for Enter */
    if (!seg) {
        uart_script_add(0, "", 0);
        seg = &usegs[nusegs - 1];
    }
    free(seg->data);
    seg->data = malloc((size_t)n);
    memcpy(seg->data, buf, (size_t)n);
    seg->len = (size_t)n;
    seg->pos = 0;
    seg->ms = 0;
    useg_cur = (int)(seg - usegs);
}

/* Offer the next host byte to the receiver if the pacing rules allow.
 *
 * Default pacing ("handshake"): a byte is delivered only when the firmware
 * is seen polling STATR with RXNE clear, the transmitter has been idle for
 * uart_idle_us, and one frame time has passed since the previous byte.
 * That mimics a terminal that waits for the echo/prompt and never overruns
 * the single receive register.  With RXNEIE set (interrupt-driven
 * receiver) polling is not required.  --uart-char-ms selects fixed pacing
 * instead, where overruns are possible exactly as on the real chip. */
static void uart_rx_service(int polled)
{
    if (!uart_script_pending()) {
        stdin_fill();
        if (!uart_script_pending()) {
            ev_set(EV_URX, EV_NEVER);
            return;
        }
    }
    if (!(us.ctlr1 & US_UE) || !(us.ctlr1 & US_RE)) {
        ev_set(EV_URX, EV_NEVER);
        return;
    }
    struct useg *s = &usegs[useg_cur];
    uint64_t ready = cycles_at_ms(s->ms);
    int fixed = uart_char_ms > 0;
    uint64_t gap = fixed ? cycles_for_us(uart_char_ms * 1000) : usart_frame_cycles();
    if (uart_rx_count && us.last_rx + gap > ready)
        ready = us.last_rx + gap;
    if (!fixed) {
        if (us.tx_busy) {
            ev_set(EV_URX, EV_NEVER);       /* retried when TX completes */
            return;
        }
        uint64_t idle = us.tx_done + cycles_for_us(uart_idle_us);
        if (uart_tx_count && idle > ready)
            ready = idle;
    }
    if (M.cyc < ready) {
        ev_set(EV_URX, ready);
        return;
    }
    ev_set(EV_URX, EV_NEVER);
    if (!fixed) {
        if (us.statr & US_RXNE)
            return;                          /* retried when DATAR is read */
        if (!polled && !(us.ctlr1 & 0x20))
            return;                          /* wait until firmware asks */
    }
    uint8_t b = s->data[s->pos++];
    if (us.statr & US_RXNE) {
        us.statr |= US_ORE;                  /* overrun: new byte is lost */
        uart_overruns++;
    } else {
        us.rdr = b;
        us.statr |= US_RXNE;
    }
    us.last_rx = M.cyc;
    uart_rx_count++;
    usart_irq();
    if (fixed || (us.ctlr1 & 0x20))
        uart_rx_service(0);                  /* schedule the next one */
}

static void urx_event(void)
{
    ev_set(EV_URX, EV_NEVER);
    uart_rx_service(0);
}

static void usart_reset(void)
{
    memset(&us, 0, sizeof us);
    us.statr = US_TXE | US_TC;
    ev_set(EV_UTX, EV_NEVER);
    usart_irq();
    gpio_af_changed(usart_tx_to_pad(), M.cyc);
}

static uint32_t usart_read(uint32_t off)
{
    switch (off) {
    case 0x00:
        if (!(us.statr & US_RXNE))
            uart_rx_service(1);
        us.sr_read_with_err = (us.statr & 0x1F) != 0;
        return us.statr;
    case 0x04: {
        uint32_t v = us.rdr;
        us.statr &= ~US_RXNE;
        if (us.sr_read_with_err) {          /* SR-then-DR read clears errors */
            us.statr &= ~0x1Fu;
            us.sr_read_with_err = 0;
        }
        usart_irq();
        uart_rx_service(0);
        return v;
    }
    case 0x08: return us.brr;
    case 0x0C: return us.ctlr1;
    case 0x10: return us.ctlr2;
    case 0x14: return us.ctlr3;
    case 0x18: return us.gpr;
    }
    return 0;
}

static void usart_write(uint32_t off, uint32_t val, uint32_t mask)
{
    static int w_dis, w_ovr;
    switch (off) {
    case 0x00:      /* RXNE, TC etc. are cleared by writing 0 */
        us.statr &= (val | ~mask) | ~0x360u;
        break;
    case 0x04:
        if (!(us.ctlr1 & US_UE) || !(us.ctlr1 & US_TE)) {
            warn_once(&w_dis, "USART1: byte written while the transmitter is disabled "
                      "(dropped)");
            break;
        }
        if (us.tx_busy) {
            if (us.tdr_full)
                warn_once(&w_ovr, "USART1: DATAR written while TXE=0 at pc=0x%08x "
                          "(previous byte lost)", M.pc);
            us.tdr = val & 0xFF;
            us.tdr_full = 1;
            us.statr &= ~US_TXE;
        } else
            usart_tx_start(val & 0xFF);
        break;
    case 0x08: us.brr = ((us.brr & ~mask) | (val & mask)) & 0xFFFF; break;
    case 0x0C:
        us.ctlr1 = ((us.ctlr1 & ~mask) | (val & mask)) & 0x3FFF;
        gpio_af_changed(usart_tx_to_pad(), M.cyc);
        uart_rx_service(0);
        break;
    case 0x10: us.ctlr2 = ((us.ctlr2 & ~mask) | (val & mask)) & 0x7F7F; break;
    case 0x14: us.ctlr3 = ((us.ctlr3 & ~mask) | (val & mask)) & 0x7FF; break;
    case 0x18: us.gpr = ((us.gpr & ~mask) | (val & mask)) & 0xFFFF; break;
    }
    usart_irq();
}

/* ----------------------------------------------------- flash controller */

#define FKEY1 0x45670123u
#define FKEY2 0xCDEF89ABu

#define FC_PG      (1u << 0)
#define FC_PER     (1u << 1)
#define FC_MER     (1u << 2)
#define FC_OBPG    (1u << 4)
#define FC_OBER    (1u << 5)
#define FC_STRT    (1u << 6)
#define FC_LOCK    (1u << 7)
#define FC_OBWRE   (1u << 9)
#define FC_ERRIE   (1u << 10)
#define FC_EOPIE   (1u << 12)
#define FC_FLOCK   (1u << 15)
#define FC_FTPG    (1u << 16)
#define FC_FTER    (1u << 17)
#define FC_BUFLOAD (1u << 18)
#define FC_BUFRST  (1u << 19)

#define FS_BSY   0x01u
#define FS_WRPRT 0x10u
#define FS_EOP   0x20u

static struct {
    uint32_t statr, ctlr, addr;
    int key_step, mkey_step, okey_step;
    int key_dead, mkey_dead;        /* wrong key: locked until reset */
    uint8_t buf[FLASH_PAGE];
    uint32_t latch_addr, latch_data;
    int latch_valid;
} fl;

static struct {
    unsigned long prog16, prog_page, erase_page, erase_1k, erase_all;
    unsigned long nonerased, ignored;
    uint16_t page_erases[FLASH_SIZE / FLASH_PAGE];
} flstat;

int flash_nonerased_mode;       /* 0 = AND bits, 1 = refuse, 2 = fault */
unsigned long flash_cut_at;     /* --flash-cut N: power fails after the N-th operation */
unsigned long flash_ops;        /* program and erase operations so far */

static void flash_irq(void)
{
    pfic_set_line(IRQ_FLASH, ((fl.statr & FS_EOP) && (fl.ctlr & FC_EOPIE)) ||
                             ((fl.statr & FS_WRPRT) && (fl.ctlr & FC_ERRIE)));
}

static void flash_begin(void)
{
    M.flash_busy = 1;
    fl.statr |= FS_BSY;
    ev_set(EV_FLASH, M.cyc + cycles_for_us(M.opt.flash_ms * 1000.0));
    if (M.opt.flash_stall)
        M.deadline = 0;         /* the CPU stalls on its next flash fetch */
    /* --flash-cut: the operation itself is done (operations are applied
     * as a whole when they start); the power goes before anything else
     * happens.  The reset is a timed request: it runs from the CPU loop. */
    if (++flash_ops == flash_cut_at) {
        logmsg("flash operation %lu done: power cut", flash_ops);
        timed_add(time_ms(M.cyc), TE_RESET, 0, NULL);
        M.deadline = 0;
    }
}

static void flash_event(void)
{
    M.flash_busy = 0;
    fl.statr = (fl.statr & ~FS_BSY) | FS_EOP;
    fl.ctlr &= ~FC_STRT;
    ev_set(EV_FLASH, EV_NEVER);
    flash_irq();
}

/* Programming can only clear bits.  Touching a cell that is not erased is
 * almost certainly a firmware bug; what the real controller does then is
 * not documented (GUESS: bits are ANDed), so it is always reported. */
static int flash_program_bytes(uint32_t off, const uint8_t *src, unsigned n)
{
    int dirty = 0;
    for (unsigned i = 0; i < n; i++)
        if (M.flash[off + i] != 0xFF && src[i] != 0xFF)
            dirty = 1;
    if (dirty) {
        static int w;
        flstat.nonerased++;
        warn_once(&w, "flash: programming non-erased cells at 0x%04x (pc=0x%08x); "
                  "%s", off, M.pc, flash_nonerased_mode == 1 ? "refused"
                  : "bits are ANDed (real behaviour undocumented)");
        if (flash_nonerased_mode == 2 || M.opt.strict)
            cpu_fault("flash: programming non-erased cells", off);
        if (flash_nonerased_mode == 1)
            return 0;
    }
    for (unsigned i = 0; i < n; i++)
        M.flash[off + i] &= src[i];
    return 1;
}

static void flash_erase(uint32_t off, uint32_t n)
{
    memset(M.flash + off, 0xFF, n);
    for (uint32_t p = off / FLASH_PAGE; p < (off + n) / FLASH_PAGE; p++)
        if (flstat.page_erases[p] < 0xFFFF)
            flstat.page_erases[p]++;
}

static int flash_addr_ok(uint32_t addr, uint32_t *off)
{
    if (addr - FLASH_ALIAS < FLASH_SIZE) {
        *off = addr - FLASH_ALIAS;
        return 1;
    }
    return 0;
}

/* A store instruction aimed at the flash array. */
static void flash_data_write(uint32_t addr, int size, uint32_t val)
{
    static int w_low, w_nopg, w_size, w_busy;
    uint32_t off;
    if (!flash_addr_ok(addr, &off)) {
        /* GUESS: programming must go through the 0x08000000 alias */
        flstat.ignored++;
        warn_once(&w_low, "store to flash through the 0x00000000 alias (0x%08x, "
                  "pc=0x%08x) ignored; program via 0x08000000", addr, M.pc);
        if (M.opt.strict)
            cpu_fault("store to flash via low alias", addr);
        return;
    }
    if (M.flash_busy) {
        flstat.ignored++;
        warn_once(&w_busy, "flash: store while BSY ignored (pc=0x%08x)", M.pc);
        return;
    }
    if ((fl.ctlr & FC_PG) && !(fl.ctlr & FC_LOCK)) {
        if (size != 2 || (addr & 1)) {
            flstat.ignored++;
            warn_once(&w_size, "flash: standard programming needs aligned half-word "
                      "stores (size %d at 0x%08x, pc=0x%08x): bus error on the real chip",
                      size, addr, M.pc);
            if (M.opt.strict)
                cpu_fault("flash: non-half-word store in PG mode", addr);
            return;
        }
        uint8_t b[2] = { val & 0xFF, (val >> 8) & 0xFF };
        flash_program_bytes(off, b, 2);
        flstat.prog16++;
        flash_begin();
    } else if ((fl.ctlr & FC_FTPG) && !(fl.ctlr & (FC_LOCK | FC_FLOCK))) {
        if (size != 4 || (addr & 3)) {
            flstat.ignored++;
            warn_once(&w_size, "flash: fast programming loads the buffer with aligned "
                      "word stores (size %d at 0x%08x)", size, addr);
            return;
        }
        fl.latch_addr = addr;
        fl.latch_data = val;
        fl.latch_valid = 1;
    } else {
        flstat.ignored++;
        warn_once(&w_nopg, "store to flash at 0x%08x without PG/FTPG or while locked "
                  "(pc=0x%08x) ignored", addr, M.pc);
        if (M.opt.strict)
            cpu_fault("store to flash while not in programming mode", addr);
    }
}

static uint32_t flashc_read(uint32_t off)
{
    switch (off) {
    case 0x00: return (uint32_t)M.flash_latency;
    case 0x0C: return fl.statr | 0x8000;
    case 0x10: return fl.ctlr;
    case 0x1C: return 0x03FFFFFC;       /* OBR: no error, not read-protected */
    case 0x20: return 0xFFFFFFFF;
    }
    return 0;
}

static void flashc_write(uint32_t off, uint32_t val, uint32_t mask)
{
    static int w_key, w_locked, w_fast, w_strt;
    uint32_t o;
    val &= mask;
    switch (off) {
    case 0x00:
        M.flash_latency = val & 3;
        if (M.flash_latency > 1) {
            static int w;
            warn_once(&w, "FLASH_ACTLR LATENCY=%d is invalid; using 1", M.flash_latency);
            M.flash_latency = 1;
        }
        cpu_recalc_costs();
        break;
    case 0x04:      /* KEYR */
        if (fl.key_dead)
            break;
        if (fl.key_step == 0 && val == FKEY1)
            fl.key_step = 1;
        else if (fl.key_step == 1 && val == FKEY2) {
            fl.key_step = 0;
            fl.ctlr &= ~FC_LOCK;
        } else {
            fl.key_dead = 1;
            warn_once(&w_key, "flash: wrong unlock sequence (0x%08x); controller "
                      "stays locked until reset", val);
        }
        break;
    case 0x08:      /* OBKEYR */
        if (fl.okey_step == 0 && val == FKEY1)
            fl.okey_step = 1;
        else if (fl.okey_step == 1 && val == FKEY2) {
            fl.okey_step = 0;
            fl.ctlr |= FC_OBWRE;
        } else
            fl.okey_step = 0;
        break;
    case 0x0C:      /* STATR: write 1 to clear EOP and WRPRTERR */
        fl.statr &= ~(val & (FS_EOP | FS_WRPRT));
        flash_irq();
        break;
    case 0x10: {    /* CTLR */
        if (fl.ctlr & FC_LOCK) {
            if (val & ~FC_LOCK)
                warn_once(&w_locked, "flash: write 0x%x to FLASH_CTLR while LOCK is set "
                          "(pc=0x%08x) ignored", val, M.pc);
            break;
        }
        if (M.flash_busy) {
            static int w;
            warn_once(&w, "flash: FLASH_CTLR written while BSY (pc=0x%08x) ignored", M.pc);
            break;
        }
        uint32_t fast = FC_FTPG | FC_FTER | FC_BUFLOAD | FC_BUFRST;
        if ((fl.ctlr & FC_FLOCK) && (val & fast)) {
            warn_once(&w_fast, "flash: fast-mode bits written while FLOCK is set "
                      "(pc=0x%08x) ignored", M.pc);
            val &= ~fast;
        }
        uint32_t keep = fl.ctlr & (FC_LOCK | FC_FLOCK | FC_OBWRE);
        fl.ctlr = (val & (FC_PG | FC_PER | FC_MER | FC_OBPG | FC_OBER | FC_ERRIE |
                          FC_EOPIE | FC_FTPG | FC_FTER | FC_LOCK | FC_FLOCK)) |
                  (keep & (FC_LOCK | FC_FLOCK)) | (keep & FC_OBWRE & val);
        if (val & FC_BUFRST) {
            memset(fl.buf, 0xFF, sizeof fl.buf);
            fl.latch_valid = 0;
            fl.statr |= FS_EOP;
        }
        if (val & FC_BUFLOAD) {
            if (fl.latch_valid) {
                memcpy(fl.buf + (fl.latch_addr & (FLASH_PAGE - 4)), &fl.latch_data, 4);
                fl.latch_valid = 0;
            }
            fl.statr |= FS_EOP;
        }
        if (val & FC_STRT) {
            if (val & FC_FTER) {
                if (flash_addr_ok(fl.addr, &o)) {
                    flash_erase(o & ~(FLASH_PAGE - 1), FLASH_PAGE);
                    flstat.erase_page++;
                }
            } else if (val & FC_FTPG) {
                if (flash_addr_ok(fl.addr, &o)) {
                    flash_program_bytes(o & ~(FLASH_PAGE - 1), fl.buf, FLASH_PAGE);
                    flstat.prog_page++;
                }
            } else if (val & FC_PER) {
                if (flash_addr_ok(fl.addr, &o)) {
                    flash_erase(o & ~1023u, 1024);
                    flstat.erase_1k++;
                }
            } else if (val & FC_MER) {
                flash_erase(0, FLASH_SIZE);
                flstat.erase_all++;
            } else if (val & FC_OBER) {
                memset(M.info + 0x800, 0xFF, 64);
            } else {
                warn_once(&w_strt, "flash: STRT without an erase/program mode bit");
                break;
            }
            if ((val & (FC_FTER | FC_FTPG | FC_PER)) && !flash_addr_ok(fl.addr, &o)) {
                static int w;
                warn_once(&w, "flash: FLASH_ADDR 0x%08x is outside 0x08000000..0x08003FFF",
                          fl.addr);
            }
            fl.ctlr |= FC_STRT;
            flash_begin();
        }
        flash_irq();
        break;
    }
    case 0x14:
        fl.addr = (fl.addr & ~mask) | val;
        break;
    case 0x24:      /* MODEKEYR */
        if (fl.mkey_dead)
            break;
        if (fl.mkey_step == 0 && val == FKEY1)
            fl.mkey_step = 1;
        else if (fl.mkey_step == 1 && val == FKEY2) {
            fl.mkey_step = 0;
            fl.ctlr &= ~FC_FLOCK;
        } else {
            fl.mkey_dead = 1;
            warn_once(&w_key, "flash: wrong fast-mode unlock sequence; stays locked "
                      "until reset");
        }
        break;
    default:
        if (!seen_addr(0x40022000 + off))
            logmsg("write to unmodelled FLASH register +0x%x = 0x%x", off, val);
    }
}

static void flash_reset(void)
{
    memset(&fl, 0, sizeof fl);
    fl.ctlr = FC_LOCK | FC_FLOCK;
    memset(fl.buf, 0xFF, sizeof fl.buf);
    M.flash_busy = 0;
    M.flash_latency = 0;
    ev_set(EV_FLASH, EV_NEVER);
}

void flash_report(FILE *fp)
{
    unsigned maxe = 0, maxp = 0;
    for (unsigned p = 0; p < FLASH_SIZE / FLASH_PAGE; p++)
        if (flstat.page_erases[p] > maxe) {
            maxe = flstat.page_erases[p];
            maxp = p;
        }
    if (!(flstat.prog16 | flstat.prog_page | flstat.erase_page | flstat.erase_1k |
          flstat.erase_all | flstat.ignored))
        return;
    fprintf(fp, "flash: %lu half-word programs, %lu page programs, %lu page erases, "
            "%lu 1K erases, %lu mass erases\n", flstat.prog16, flstat.prog_page,
            flstat.erase_page, flstat.erase_1k, flstat.erase_all);
    fprintf(fp, "flash: %lu writes to non-erased cells, %lu ignored stores, most-erased "
            "page 0x%04x (%u times)\n", flstat.nonerased, flstat.ignored,
            maxp * FLASH_PAGE, maxe);
}

/* ------------------------------------------------------------------ bus */

/* Registers of peripherals we do not model keep whatever was written. */
static struct { uint32_t addr, val; } dummy[64];
static int ndummy;

static uint32_t dummy_read(uint32_t addr)
{
    for (int i = 0; i < ndummy; i++)
        if (dummy[i].addr == addr)
            return dummy[i].val;
    if (!seen_addr(addr))
        logmsg("read of unmodelled peripheral register 0x%08x at pc=0x%08x (returns 0)",
               addr, M.pc);
    return 0;
}

static void dummy_write(uint32_t addr, uint32_t val, uint32_t mask)
{
    if (!seen_addr(addr))
        logmsg("write to unmodelled peripheral register 0x%08x = 0x%x at pc=0x%08x "
               "(stored, no effect)", addr, val, M.pc);
    for (int i = 0; i < ndummy; i++)
        if (dummy[i].addr == addr) {
            dummy[i].val = (dummy[i].val & ~mask) | (val & mask);
            return;
        }
    if (ndummy < 64) {
        dummy[ndummy].addr = addr;
        dummy[ndummy++].val = val & mask;
    }
}

static int is_periph(uint32_t a)
{
    return (a >= 0x40000000u && a < 0x40024000u) ||
           (a >= 0xE000E000u && a < 0xE000F100u);
}

static uint32_t periph_read32(uint32_t a)
{
    uint32_t base = a & ~0x3FFu, off = a & 0x3FF;
    switch (base) {
    case 0x40000000: return clk_on(CLK_TIM2) ? tim_read(1, off) : 0;
    case 0x40010000:
        if (!clk_on(CLK_AFIO)) return 0;
        return off == 4 ? afio.pcfr1 : off == 8 ? afio.exticr : 0;
    case 0x40010400: return exti_read(off);
    case 0x40010800: return clk_on(CLK_GPIOA) ? gpio_read(PORT_A, off) : 0;
    case 0x40011000: return clk_on(CLK_GPIOC) ? gpio_read(PORT_C, off) : 0;
    case 0x40011400: return clk_on(CLK_GPIOD) ? gpio_read(PORT_D, off) : 0;
    case 0x40012C00: return clk_on(CLK_TIM1) ? tim_read(0, off) : 0;
    case 0x40013800: return clk_on(CLK_USART1) ? usart_read(off) : 0;
    case 0x40021000: return rcc_read(off);
    case 0x40022000: return flashc_read(off);
    case 0xE000E000: case 0xE000E400: case 0xE000E800: case 0xE000EC00:
        return pfic_read(a - 0xE000E000);
    case 0xE000F000: return stk_read(off);
    }
    return dummy_read(a);
}

static void periph_write32(uint32_t a, uint32_t val, uint32_t mask)
{
    uint32_t base = a & ~0x3FFu, off = a & 0x3FF;
    switch (base) {
    case 0x40000000: if (clk_on(CLK_TIM2)) tim_write(1, off, val, mask); return;
    case 0x40010000: if (clk_on(CLK_AFIO)) afio_write(off, val, mask); return;
    case 0x40010400: exti_write(off, val, mask); return;
    case 0x40010800: if (clk_on(CLK_GPIOA)) gpio_write(PORT_A, off, val, mask); return;
    case 0x40011000: if (clk_on(CLK_GPIOC)) gpio_write(PORT_C, off, val, mask); return;
    case 0x40011400: if (clk_on(CLK_GPIOD)) gpio_write(PORT_D, off, val, mask); return;
    case 0x40012C00: if (clk_on(CLK_TIM1)) tim_write(0, off, val, mask); return;
    case 0x40013800: if (clk_on(CLK_USART1)) usart_write(off, val, mask); return;
    case 0x40021000: rcc_write(off, val, mask); return;
    case 0x40022000: flashc_write(off, val, mask); return;
    case 0xE000E000: case 0xE000E400: case 0xE000E800: case 0xE000EC00:
        pfic_write(a - 0xE000E000, val, mask);
        return;
    case 0xE000F000: stk_write(off, val, mask); return;
    }
    dummy_write(a, val, mask);
}

static const uint32_t size_mask[5] = { 0, 0xFF, 0xFFFF, 0, 0xFFFFFFFF };

uint32_t bus_read(uint32_t addr, int size)
{
    uint32_t off = addr & ~FLASH_ALIAS;
    if (off < FLASH_SIZE && (addr >> 28) == 0) {
        if (M.flash_busy && M.opt.flash_stall)
            cpu_flash_data_stall();
        M.cyc += M.wdata_cost;
        uint32_t v = 0;
        memcpy(&v, M.flash + off, size);    /* array is padded past the end */
        return v;
    }
    if (addr - INFO_BASE < INFO_SIZE) {
        uint32_t v = 0;
        for (int i = 0; i < size && addr - INFO_BASE + i < INFO_SIZE; i++)
            v |= (uint32_t)M.info[addr - INFO_BASE + i] << (8 * i);
        return v;
    }
    if (is_periph(addr)) {
        periph_sync();
        unsigned sh = 8 * (addr & 3);
        return (periph_read32(addr & ~3u) >> sh) & size_mask[size];
    }
    static int w;
    if (M.opt.strict)
        cpu_fault("load from unmapped address", addr);
    else
        warn_once(&w, "load from unmapped address 0x%08x at pc=0x%08x (returns 0; "
                  "further ones not reported)", addr, M.pc);
    return 0;
}

void bus_write(uint32_t addr, int size, uint32_t val)
{
    uint32_t off = addr & ~FLASH_ALIAS;
    if (off < FLASH_SIZE && (addr >> 28) == 0) {
        periph_sync();
        flash_data_write(addr, size, val);
        return;
    }
    if (is_periph(addr)) {
        periph_sync();
        unsigned sh = 8 * (addr & 3);
        periph_write32(addr & ~3u, val << sh, size_mask[size] << sh);
        return;
    }
    static int w;
    if (addr - INFO_BASE < INFO_SIZE) {
        static int wi;
        warn_once(&wi, "store to boot/option-byte area 0x%08x ignored (option byte "
                  "programming is not modelled)", addr);
        return;
    }
    if (M.opt.strict)
        cpu_fault("store to unmapped address", addr);
    else
        warn_once(&w, "store to unmapped address 0x%08x at pc=0x%08x (ignored; "
                  "further ones not reported)", addr, M.pc);
}

/* ---------------------------------------------------------------- reset */

void periph_reset(int power_on)
{
    static int built;
    if (!built) {
        nets_build();
        built = 1;
    }
    for (int i = 0; i < EV_N; i++)
        if (i != EV_TIMED && i != EV_PS2)
            M.ev_when[i] = EV_NEVER;
    M.irq_line = 0;

    memset(&rcc, 0, sizeof rcc);
    rcc.ctlr = 0x00000083 | (0x24 << 8);
    rcc.cfgr0 = 0x00000020;                 /* HPRE = /3: 8 MHz after reset */
    rcc.ahbpcenr = 0x14;
    rcc.rstsckr = power_on ? 0x0C000000 : 0x14000000;   /* POR+PIN or SFT+PIN */
    memset(&stk, 0, sizeof stk);
    stk.t0 = M.cyc;
    memset(&exti, 0, sizeof exti);
    memset(&afio, 0, sizeof afio);
    for (int p = 0; p < 3; p++) {
        gpio[p].cfglr = 0x44444444;
        gpio[p].outdr = 0;
        gpio[p].lckr = 0;
    }
    memset(tims, 0, sizeof tims);
    for (int w = 0; w < 2; w++) {
        tims[w].arr = tims[w].arr_act = 0xFFFF;
        tims[w].t0 = M.cyc;
    }
    memset(&us, 0, sizeof us);
    us.statr = US_TXE | US_TC;
    flash_reset();
    ndummy = 0;
    clock_changed();
    cpu_recalc_costs();
    nets_resolve_all();
    ev_recalc();
}

void system_reset(int power_cycle)
{
    cpu_reset();
    periph_reset(power_cycle);
    if (power_cycle) {
        if (M.opt.ram_fill >= 0)
            memset(M.ram, M.opt.ram_fill, RAM_SIZE);
        else {
            /* SRAM powers up with junk; make it deterministic junk */
            uint32_t s = 0x2545F491u ^ (uint32_t)M.cyc;
            for (unsigned i = 0; i < RAM_SIZE; i++) {
                s ^= s << 13; s ^= s >> 17; s ^= s << 5;
                M.ram[i] = (uint8_t)(s >> 11);
            }
        }
    }
    M.deadline = 0;
}

int periph_take_reset_request(void)
{
    int r = reset_request;
    reset_request = 0;
    return r;
}
