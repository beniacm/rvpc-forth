/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * ch32emu - QingKe V2A core: RV32EC + Zicsr + WCH "XW" compressed
 * byte/half-word instructions, PFIC interrupt entry/exit with Hardware
 * Prologue/Epilogue (HPE) and two-level nesting, and the cycle model.
 *
 * Interrupt behaviour follows the "QingKe V2 Microprocessor Manual" V1.3
 * (chapters 2, 3 and 7).  Where the manual is silent the choice made here
 * is marked GUESS.
 */
#include <string.h>
#include <stdlib.h>
#include "emu.h"

struct machine M;

#define MSTATUS_MIE    0x00000008u
#define MSTATUS_MPIE   0x00000080u
#define MSTATUS_MPP    0x00001800u
#define MSTATUS_MPOP   0x00800000u
#define MSTATUS_MPPOP  0x01000000u
#define MSTATUS_WMASK  (MSTATUS_MIE | MSTATUS_MPIE | MSTATUS_MPOP | MSTATUS_MPPOP)

#define INTSYSCR_HWSTKEN 1u
#define INTSYSCR_INESTEN 2u

/* ------------------------------------------------------------ utilities */

void cpu_stop(const char *reason, int code)
{
    if (!M.stop) {
        M.stop = 1;
        M.stop_reason = reason;
        M.exit_code = code;
    }
    M.deadline = 0;
}

void cpu_dump_regs(FILE *fp)
{
    static const char *nm[16] = { "zero", "ra", "sp", "gp", "tp", "t0", "t1",
        "t2", "s0", "s1", "a0", "a1", "a2", "a3", "a4", "a5" };
    for (int i = 0; i < 16; i++)
        fprintf(fp, "  %-4s %08x%s", nm[i], M.x[i], (i & 3) == 3 ? "\n" : "");
    fprintf(fp, "  mstatus %08x  mepc %08x  mcause %08x  mtvec %08x  intsyscr %x"
            "  depth %d\n", M.mstatus, M.mepc, M.mcause, M.mtvec, M.intsyscr,
            M.depth);
}

/* Report something the real chip would not tolerate (or that we cannot
 * model).  In strict mode this ends the run; otherwise it is logged a few
 * times and execution continues leniently. */
void cpu_fault(const char *what, uint32_t addr)
{
    static int shown;
    if (M.opt.strict || shown < 8) {
        uint32_t off = 0;
        const char *s = sym_lookup(M.pc, &off);
        char sym[96] = "";
        if (s)
            snprintf(sym, sizeof sym, " <%s+0x%x>", s, off);
        fprintf(stderr, "ch32emu: %s: addr=0x%08x pc=0x%08x%s cycle=%llu "
                "t=%.4fms\n", what, addr, M.pc, sym,
                (unsigned long long)M.cyc, time_ms(M.cyc));
        if (M.opt.strict || shown < 2)
            cpu_dump_regs(stderr);
        if (++shown == 8 && !M.opt.strict)
            fprintf(stderr, "ch32emu: (further fault reports suppressed)\n");
    }
    if (M.opt.strict)
        cpu_stop("strict-mode fault", 3);
}

/* Derive effective costs from the configurable model and the number of
 * flash wait states.  Code running from RAM never pays wait states. */
void cpu_recalc_costs(void)
{
    const struct costs *k = &M.cost;
    for (int fl = 0; fl < 2; fl++) {
        int ws = fl ? M.flash_latency : 0;
        for (int w = 0; w < 2; w++) {
            struct ecost *e = &M.ec[fl][w];
            int x = w ? k->w32 * ws : 0;
            int j = k->wjump * ws;
            e->alu = k->alu + x;
            e->load = k->load + x;
            e->store = k->store + x;
            e->br_nt = k->br_nt + x;
            e->br_t = k->br_t + x + j;
            e->jump = k->jump + x + j;
            e->csr = k->csr + x;
            e->mret = k->mret + x + j;
        }
    }
    /* vector table and handlers are assumed to live in flash */
    M.irq_entry_cost = k->irq + k->wjump * M.flash_latency;
    M.wdata_cost = k->wdata * M.flash_latency;
}

/* ---------------------------------------------------------- accounting */

void acct_switch(int newctx, uint64_t now)
{
    M.ctx_cycles[M.ctx] += now - M.ctx_since;
    M.ctx = newctx;
    M.ctx_since = now;
}

void acct_reset_window(void)
{
    memset(M.ctx_cycles, 0, sizeof M.ctx_cycles);
    memset(M.irq_count, 0, sizeof M.irq_count);
    memset(M.irq_max, 0, sizeof M.irq_max);
    memset(M.irq_lat_max, 0, sizeof M.irq_lat_max);
    memset(M.irq_lat_sum, 0, sizeof M.irq_lat_sum);
    memset(M.irq_lat_n, 0, sizeof M.irq_lat_n);
    for (int i = 0; i < NIRQ; i++)
        M.irq_lat_min[i] = UINT64_MAX;
    M.sleep_cycles = M.stall_cycles = 0;
    M.ctx_since = M.cyc;
    M.acct_start = M.cyc;
}

/* Time passes without the CPU executing (WFI sleep, flash stall). */
static void skip_to(uint64_t target, uint64_t *bucket)
{
    if (target > M.cyc) {
        uint64_t d = target - M.cyc;
        *bucket += d;
        M.ctx_since += d;       /* do not bill the current context */
        M.cyc = target;
    }
}

/* -------------------------------------------------------- data memory */

static int misaligned(const char *what, uint32_t addr)
{
    static int warned;
    if (M.opt.strict) {
        cpu_fault(what, addr);
        return 1;
    }
    if (!warned && !M.opt.quiet) {
        warned = 1;
        cpu_fault(what, addr);
        fprintf(stderr, "ch32emu: misaligned access allowed (the real chip "
                "reportedly traps; use --strict to stop here)\n");
    }
    return 0;
}

static uint32_t rd_slow(uint32_t a, int size)
{
    if (a & (size - 1))
        if (misaligned("misaligned load", a))
            return 0;
    uint32_t off = a - RAM_BASE;
    if (off <= RAM_SIZE - size) {
        uint32_t v = 0;
        memcpy(&v, M.ram + off, size);
        return v;
    }
    return bus_read(a, size);
}

static void wr_slow(uint32_t a, int size, uint32_t v)
{
    if (a & (size - 1))
        if (misaligned("misaligned store", a))
            return;
    uint32_t off = a - RAM_BASE;
    if (off <= RAM_SIZE - size) {
        memcpy(M.ram + off, &v, size);
        return;
    }
    bus_write(a, size, v);
}

static inline uint32_t rd32(uint32_t a)
{
    uint32_t off = a - RAM_BASE;
    if (likely(off <= RAM_SIZE - 4 && !(a & 3))) {
        uint32_t v;
        memcpy(&v, M.ram + off, 4);
        return v;
    }
    return rd_slow(a, 4);
}

static inline uint32_t rd16(uint32_t a)
{
    uint32_t off = a - RAM_BASE;
    if (likely(off <= RAM_SIZE - 2 && !(a & 1))) {
        uint16_t v;
        memcpy(&v, M.ram + off, 2);
        return v;
    }
    return rd_slow(a, 2) & 0xFFFF;
}

static inline uint32_t rd8(uint32_t a)
{
    uint32_t off = a - RAM_BASE;
    if (likely(off < RAM_SIZE))
        return M.ram[off];
    return rd_slow(a, 1) & 0xFF;
}

static inline void wr32(uint32_t a, uint32_t v)
{
    uint32_t off = a - RAM_BASE;
    if (likely(off <= RAM_SIZE - 4 && !(a & 3)))
        memcpy(M.ram + off, &v, 4);
    else
        wr_slow(a, 4, v);
}

static inline void wr16(uint32_t a, uint32_t v)
{
    uint32_t off = a - RAM_BASE;
    if (likely(off <= RAM_SIZE - 2 && !(a & 1))) {
        uint16_t h = (uint16_t)v;
        memcpy(M.ram + off, &h, 2);
    } else
        wr_slow(a, 2, v & 0xFFFF);
}

static inline void wr8(uint32_t a, uint32_t v)
{
    uint32_t off = a - RAM_BASE;
    if (likely(off < RAM_SIZE))
        M.ram[off] = (uint8_t)v;
    else
        wr_slow(a, 1, v & 0xFF);
}

/* ------------------------------------------------- traps and interrupts */

/* Registers saved by the Hardware Prologue, in the order of Table 3-3 of
 * the QingKe V2 manual: x1 at N-4, x5 at N-8 ... x15 at N-40; SP = N-48. */
static const uint8_t hpe_regs[10] = { 1, 5, 6, 7, 10, 11, 12, 13, 14, 15 };

static void enter_trap(int irq, uint32_t cause, uint32_t epc)
{
    uint64_t now = M.cyc;

    /* GUESS: the core keeps mepc/mcause of the interrupted level so that a
     * nested "WCH-Interrupt-fast" handler (which saves nothing itself) can
     * return correctly.  We restore them on the matching mret. */
    if (M.depth < 4) {
        M.nest[M.depth].mepc = M.mepc;
        M.nest[M.depth].mcause = M.mcause;
        M.nest[M.depth].irq = irq;
        M.depth++;
    } else {
        cpu_fault("trap nesting deeper than 4 (runaway exception?)", epc);
        M.nest[3].irq = irq;
    }
    M.mepc = epc;
    M.mcause = cause;

    uint32_t ms = M.mstatus;
    uint32_t mie = ms & MSTATUS_MIE;
    ms &= ~(MSTATUS_MPIE | MSTATUS_MPPOP);
    if (mie)
        ms |= MSTATUS_MPIE;
    if (ms & MSTATUS_MPOP)
        ms |= MSTATUS_MPPOP;
    /* "MIE will not be cleared before entering the last level": with
     * nesting enabled level 1 keeps MIE, level 2 clears it. */
    if (!((M.intsyscr & INTSYSCR_INESTEN) && M.depth == 1))
        ms &= ~MSTATUS_MIE;

    int cost = M.irq_entry_cost;
    if (M.intsyscr & INTSYSCR_HWSTKEN) {
        uint32_t n = M.x[2];
        for (int i = 0; i < 10; i++)
            wr32(n - 4 * (i + 1), M.x[hpe_regs[i]]);
        M.x[2] = n - 48;
        ms |= MSTATUS_MPOP;
        cost += M.cost.hpe_push;
    } else {
        ms &= ~MSTATUS_MPOP;
    }
    M.mstatus = ms;
    M.irq_active |= 1ull << irq;

    /* Vectoring: mtvec bit0 selects per-interrupt entries, bit1 says the
     * table holds absolute addresses instead of instructions.  Exceptions
     * use entry 3 (the "HardFault" slot of WCH's startup files).  Vector
     * Table Free channels bypass the table. */
    uint32_t base = M.mtvec & ~3u;
    uint32_t n = (M.mtvec & 1) ? (uint32_t)irq : 0;
    uint32_t target;
    int vtf = -1;
    for (int i = 0; i < 2; i++)
        if ((M.vtfaddr[i] & 1) && ((M.vtfidr >> (8 * i)) & 0xFF) == (uint32_t)irq
            && irq >= 12)
            vtf = i;
    if (vtf >= 0)
        target = M.vtfaddr[vtf] & ~1u;
    else if (M.mtvec & 2)
        target = rd32(base + 4 * n) & ~1u;
    else
        target = base + 4 * n;
    M.pc = target;

    M.irq_count[irq]++;
    M.irq_enter[irq] = now;
    acct_switch(irq, now);
    M.cyc += cost;

    if (M.opt.trace && M.opt.trace_fp)
        fprintf(M.opt.trace_fp, "%12llu  ---- %s %d -> %08x (mepc %08x, depth %d)\n",
                (unsigned long long)now, (cause >> 31) ? "irq" : "exception",
                (cause >> 31) ? irq : (int)cause, target, epc, M.depth);
}

static void exception(uint32_t code, uint32_t tval)
{
    static int shown;
    if (code != 11 && !(code == 3 && !M.opt.strict)) {
        /* anything but ecall/ebreak is almost certainly a firmware bug */
        static const char *names[12] = {
            "instruction address misaligned", "instruction fetch fault",
            "illegal instruction", "breakpoint", "load misaligned",
            "load access fault", "store misaligned", "store access fault",
            "ecall-U", "?", "?", "ecall-M" };
        char buf[64];
        snprintf(buf, sizeof buf, "exception %u (%s)", code, names[code % 12]);
        cpu_fault(buf, tval);
        if (M.stop)
            return;
    } else if (shown < 4 && !M.opt.quiet) {
        shown++;
        fprintf(stderr, "ch32emu: %s at pc=0x%08x\n",
                code == 11 ? "ecall" : "ebreak", M.pc);
    }
    enter_trap(IRQ_EXC, code, M.pc);
}

static void do_mret(void)
{
    uint64_t now = M.cyc;
    uint32_t ms = M.mstatus;

    M.pc = M.mepc & ~1u;
    /* MIE <- MPIE, MPIE <- 1 */
    ms = (ms & ~MSTATUS_MIE) | ((ms & MSTATUS_MPIE) ? MSTATUS_MIE : 0) | MSTATUS_MPIE;
    /* Hardware Epilogue, controlled by MPOP (set at entry when HPE was on).
     * The start-up code's "mret into main" has MPOP=0 and pops nothing. */
    if (ms & MSTATUS_MPOP) {
        uint32_t n = M.x[2] + 48;
        for (int i = 0; i < 10; i++)
            M.x[hpe_regs[i]] = rd32(n - 4 * (i + 1));
        M.x[2] = n;
        M.cyc += M.cost.hpe_pop;
    }
    /* MPOP <- MPPOP */
    ms = (ms & ~(MSTATUS_MPOP | MSTATUS_MPPOP)) | ((ms & MSTATUS_MPPOP) ? MSTATUS_MPOP : 0);
    M.mstatus = ms;

    if (M.depth > 0) {
        M.depth--;
        int irq = M.nest[M.depth].irq;
        M.irq_active &= ~(1ull << irq);
        uint64_t dur = now - M.irq_enter[irq];
        if (dur > M.irq_max[irq])
            M.irq_max[irq] = dur;
        M.mepc = M.nest[M.depth].mepc;
        M.mcause = M.nest[M.depth].mcause;
        acct_switch(M.depth ? M.nest[M.depth - 1].irq : CTX_FG, M.cyc);
    }
    if (M.opt.trace && M.opt.trace_fp)
        fprintf(M.opt.trace_fp, "%12llu  ---- mret -> %08x (depth %d)\n",
                (unsigned long long)now, M.pc, M.depth);
    irq_kick();
}

/* Choose and take the best pending interrupt, if any may be taken now.
 * Priority byte: bits 7:6 are used; with nesting enabled bit 7 is the
 * pre-emption bit.  Smaller value = more urgent; ties go to the lower
 * interrupt number. */
static void irq_poll(void)
{
    if (!(M.mstatus & MSTATUS_MIE))
        return;
    uint64_t pend = (M.irq_latch | M.irq_line) & M.irq_enable & ~M.irq_active;
    if (!pend)
        return;
    int best = -1;
    unsigned bestp = 0x100;
    unsigned thr = M.ithresdr & 0xC0;
    for (uint64_t m = pend; m; m &= m - 1) {
        int n = __builtin_ctzll(m);
        unsigned p = M.iprior[n] & 0xC0;
        if (thr && p >= thr)
            continue;
        if (p < bestp) {
            bestp = p;
            best = n;
        }
    }
    if (best < 0)
        return;
    if (M.depth > 0) {
        int cur = M.nest[M.depth - 1].irq;
        if (!(M.intsyscr & INTSYSCR_INESTEN) || M.depth >= 2 || cur < 12)
            return;
        if ((bestp & 0x80) >= (M.iprior[cur] & 0x80u))
            return;
    }
    M.irq_latch &= ~(1ull << best);
    if (M.irq_req[best]) {
        uint64_t lat = M.cyc - M.irq_req[best];
        if (lat < M.irq_lat_min[best]) M.irq_lat_min[best] = lat;
        if (lat > M.irq_lat_max[best]) M.irq_lat_max[best] = lat;
        M.irq_lat_sum[best] += lat;
        M.irq_lat_n[best]++;
        M.irq_req[best] = 0;
    }
    enter_trap(best, 0x80000000u | (uint32_t)best, M.pc);
}

/* ------------------------------------------------------------------ CSR */

static int csr_read(uint32_t n, uint32_t *v)
{
    switch (n) {
    case 0x300: *v = M.mstatus | MSTATUS_MPP; return 1;   /* M-mode only */
    case 0x301: *v = 0x40800014; return 1;                /* misa: RV32EC+X */
    case 0x305: *v = M.mtvec; return 1;
    case 0x340: *v = M.mscratch; return 1;
    case 0x341: *v = M.mepc; return 1;
    case 0x342: *v = M.mcause; return 1;
    case 0x804: *v = M.intsyscr; return 1;
    case 0xF11: *v = 0; return 1;
    case 0xF12: *v = 0xDC68D841; return 1;                /* marchid WCH-V2A */
    case 0xF13: *v = 0xDC688001; return 1;                /* mimpid */
    case 0xF14: *v = 0; return 1;
    case 0x7B0: case 0x7B1: case 0x7B2: case 0x7B3:       /* debug CSRs */
        *v = 0; return 1;
    }
    return 0;
}

static int csr_write(uint32_t n, uint32_t v)
{
    switch (n) {
    case 0x300:
        M.mstatus = v & MSTATUS_WMASK;
        irq_kick();
        return 1;
    case 0x301: return 1;
    case 0x305: M.mtvec = v; return 1;
    case 0x340: M.mscratch = v; return 1;
    case 0x341: M.mepc = v & ~1u; return 1;
    case 0x342: M.mcause = v; return 1;
    case 0x804: M.intsyscr = v & 7; irq_kick(); return 1;
    case 0x7B0: case 0x7B1: case 0x7B2: case 0x7B3: return 1;
    }
    return 0;
}

/* ---------------------------------------------------------------- trace */

static uint32_t trace_regs[16];
static int trace_open_line;

static void trace_finish_line(void)
{
    if (!trace_open_line)
        return;
    FILE *fp = M.opt.trace_fp;
    for (int i = 1; i < 16; i++)
        if (M.x[i] != trace_regs[i])
            fprintf(fp, "  x%d=%08x", i, M.x[i]);
    fputc('\n', fp);
    trace_open_line = 0;
}

static void trace_insn(void)
{
    FILE *fp = M.opt.trace_fp;
    trace_finish_line();
    if (M.opt.trace_count == 0) {
        M.opt.trace = 0;
        return;
    }
    if (M.opt.trace_count > 0)
        M.opt.trace_count--;
    uint32_t pc = M.pc, insn = 0;
    uint32_t off = pc & ~FLASH_ALIAS;
    const uint8_t *p = NULL;
    if (off < FLASH_SIZE) p = M.flash + off;
    else if (pc - RAM_BASE < RAM_SIZE) p = M.ram + (pc - RAM_BASE);
    if (p)
        memcpy(&insn, p, 4);
    char buf[80];
    disas(buf, sizeof buf, pc, insn);
    uint32_t so = 0;
    const char *s = sym_lookup(pc, &so);
    if (s && so == 0)
        fprintf(fp, "%s:\n", s);
    if ((insn & 3) == 3)
        fprintf(fp, "%12llu  %08x: %08x  %-28s", (unsigned long long)M.cyc, pc, insn, buf);
    else
        fprintf(fp, "%12llu  %08x: %04x      %-28s", (unsigned long long)M.cyc, pc,
                insn & 0xFFFF, buf);
    memcpy(trace_regs, M.x, sizeof trace_regs);
    trace_open_line = 1;
}

/* ------------------------------------------------------------ slow path */

static inline int pc_in_flash(uint32_t pc)
{
    return (pc & ~FLASH_ALIAS) < FLASH_SIZE;
}

/* Freeze the CPU until the flash operation in progress has finished.
 * Everything else (timers, pins) keeps running; interrupts stay pending. */
static void flash_stall(int in_cpu_loop)
{
    while (M.flash_busy && !M.stop) {
        skip_to(M.ev_when[EV_FLASH], &M.stall_cycles);
        if (in_cpu_loop)
            events_run();
        else
            events_sync();      /* mid-instruction: no stop/reset requests */
    }
}

/* A data read hit the flash array while it is busy (code running from RAM). */
void cpu_flash_data_stall(void)
{
    flash_stall(0);
}

static void slow(void)
{
    if (M.cyc >= M.ev_min)
        events_run();
    if (M.stop)
        return;
    if (periph_take_reset_request()) {
        logmsg("system reset requested by firmware at %.3f ms", time_ms(M.cyc));
        system_reset(0);
    }
    if (M.flash_busy && M.opt.flash_stall && pc_in_flash(M.pc))
        flash_stall(1);
    if (M.irq_check) {
        M.irq_check = 0;
        irq_poll();
    }
    while (M.sleeping && !M.stop) {
        /* WFI wakes on any enabled pending interrupt, even with MIE=0 */
        if ((M.irq_latch | M.irq_line) & M.irq_enable & ~M.irq_active) {
            M.sleeping = 0;
            M.irq_check = 0;
            irq_poll();
            break;
        }
        if (M.ev_min == EV_NEVER) {
            cpu_stop("WFI with nothing left that could wake the CPU", 0);
            break;
        }
        skip_to(M.ev_min, &M.sleep_cycles);
        events_run();
    }
    if (M.stop)
        return;
    if (M.opt.trace)
        trace_insn();
    M.deadline = M.ev_min;
    if (M.opt.trace || M.irq_check || (M.flash_busy && M.opt.flash_stall))
        M.deadline = 0;
}

/* --------------------------------------------------------- interpreter */

#define SEXT(v, bits) ((int32_t)((uint32_t)(v) << (32 - (bits))) >> (32 - (bits)))

void cpu_run(void)
{
    uint32_t *const x = M.x;

    while (!M.stop) {
        if (unlikely(M.cyc >= M.deadline)) {
            slow();
            if (M.stop)
                break;
        }

        uint32_t pc = M.pc;
        const uint8_t *p;
        int fl;
        uint32_t off = pc & ~FLASH_ALIAS;
        if (likely(off < FLASH_SIZE)) {
            p = M.flash + off;
            fl = 1;
        } else if (pc - RAM_BASE < RAM_SIZE) {
            p = M.ram + (pc - RAM_BASE);
            fl = 0;
        } else {
            exception(1, pc);
            continue;
        }
        uint32_t insn = p[0] | (uint32_t)p[1] << 8;
        M.icount++;

        if ((insn & 3) != 3) {
            /* ---------------------------------------- 16-bit instructions */
            const struct ecost *c = &M.ec[fl][0];
            uint32_t npc = pc + 2;
            uint32_t rdp = 8 + ((insn >> 2) & 7);    /* rd'/rs2' */
            uint32_t rsp = 8 + ((insn >> 7) & 7);    /* rs1'     */
            uint32_t rfull = (insn >> 7) & 31;       /* rd/rs1   */
            uint32_t rs2 = (insn >> 2) & 31;
            uint32_t imm;

            switch ((insn & 3) << 3 | (insn >> 13)) {
            /* ---- quadrant 0 ---- */
            case 0x00:  /* c.addi4spn */
                imm = ((insn >> 7) & 0x30) | ((insn >> 1) & 0x3C0) |
                      ((insn >> 4) & 0x4) | ((insn >> 2) & 0x8);
                if (!imm) goto illegal;
                x[rdp] = x[2] + imm;
                M.cyc += c->alu;
                break;
            case 0x01:  /* XW c.lbu rd', uimm(rs1') */
                if (!M.opt.xw) goto illegal;
                imm = ((insn >> 12) & 1) | ((insn >> 7) & 0x18) | ((insn >> 4) & 0x6);
                x[rdp] = rd8(x[rsp] + imm);
                M.cyc += c->load;
                break;
            case 0x02:  /* c.lw */
                imm = ((insn >> 7) & 0x38) | ((insn >> 4) & 0x4) | ((insn << 1) & 0x40);
                x[rdp] = rd32(x[rsp] + imm);
                M.cyc += c->load;
                break;
            case 0x04:  /* XW c.lbusp/c.lhusp/c.sbsp/c.shsp r', uimm(sp) */
                if (!M.opt.xw || (insn & 0x1000)) goto illegal;
                imm = (insn >> 7) & 0x1F;
                switch ((insn >> 5) & 3) {
                case 0: x[rdp] = rd8(x[2] + imm); M.cyc += c->load; break;
                case 1: x[rdp] = rd16(x[2] + imm); M.cyc += c->load; break;
                case 2: M.cyc += c->store; wr8(x[2] + imm, x[rdp]); break;
                case 3: M.cyc += c->store; wr16(x[2] + imm, x[rdp]); break;
                }
                break;
            case 0x05:  /* XW c.sb rs2', uimm(rs1') */
                if (!M.opt.xw) goto illegal;
                imm = ((insn >> 12) & 1) | ((insn >> 7) & 0x18) | ((insn >> 4) & 0x6);
                M.cyc += c->store;
                wr8(x[rsp] + imm, x[rdp]);
                break;
            case 0x06:  /* c.sw */
                imm = ((insn >> 7) & 0x38) | ((insn >> 4) & 0x4) | ((insn << 1) & 0x40);
                M.cyc += c->store;
                wr32(x[rsp] + imm, x[rdp]);
                break;

            /* ---- quadrant 1 ---- */
            case 0x08:  /* c.addi / c.nop */
                if (rfull & 16) goto illegal;
                imm = SEXT(((insn >> 7) & 0x20) | ((insn >> 2) & 0x1F), 6);
                if (rfull) x[rfull] += imm;
                M.cyc += c->alu;
                break;
            case 0x09:  /* c.jal */
            case 0x0D:  /* c.j */
                imm = ((insn >> 1) & 0x800) | ((insn >> 7) & 0x10) | ((insn >> 1) & 0x300) |
                      ((insn << 2) & 0x400) | ((insn >> 1) & 0x40) | ((insn << 1) & 0x80) |
                      ((insn >> 2) & 0xE) | ((insn << 3) & 0x20);
                if (!(insn & 0x8000)) x[1] = npc;
                npc = pc + SEXT(imm, 12);
                M.cyc += c->jump;
                break;
            case 0x0A:  /* c.li */
                if (rfull & 16) goto illegal;
                imm = SEXT(((insn >> 7) & 0x20) | ((insn >> 2) & 0x1F), 6);
                if (rfull) x[rfull] = imm;
                M.cyc += c->alu;
                break;
            case 0x0B:  /* c.addi16sp / c.lui */
                if (rfull & 16) goto illegal;
                if (rfull == 2) {
                    imm = ((insn >> 3) & 0x200) | ((insn >> 2) & 0x10) | ((insn << 1) & 0x40) |
                          ((insn << 4) & 0x180) | ((insn << 3) & 0x20);
                    if (!imm) goto illegal;
                    x[2] += SEXT(imm, 10);
                } else {
                    imm = ((insn << 5) & 0x20000) | ((insn << 10) & 0x1F000);
                    if (!imm) goto illegal;
                    if (rfull) x[rfull] = SEXT(imm, 18);
                }
                M.cyc += c->alu;
                break;
            case 0x0C:  /* c.srli c.srai c.andi c.sub c.xor c.or c.and */
                switch ((insn >> 10) & 3) {
                case 0:
                    if (insn & 0x1000) goto illegal;
                    x[rsp] >>= (insn >> 2) & 31;
                    break;
                case 1:
                    if (insn & 0x1000) goto illegal;
                    x[rsp] = (uint32_t)((int32_t)x[rsp] >> ((insn >> 2) & 31));
                    break;
                case 2:
                    x[rsp] &= SEXT(((insn >> 7) & 0x20) | ((insn >> 2) & 0x1F), 6);
                    break;
                case 3:
                    if (insn & 0x1000) goto illegal;
                    switch ((insn >> 5) & 3) {
                    case 0: x[rsp] -= x[rdp]; break;
                    case 1: x[rsp] ^= x[rdp]; break;
                    case 2: x[rsp] |= x[rdp]; break;
                    case 3: x[rsp] &= x[rdp]; break;
                    }
                    break;
                }
                M.cyc += c->alu;
                break;
            case 0x0E:  /* c.beqz */
            case 0x0F:  /* c.bnez */
                if ((x[rsp] == 0) == !(insn & 0x2000)) {
                    imm = ((insn >> 4) & 0x100) | ((insn >> 7) & 0x18) | ((insn << 1) & 0xC0) |
                          ((insn >> 2) & 0x6) | ((insn << 3) & 0x20);
                    npc = pc + SEXT(imm, 9);
                    M.cyc += c->br_t;
                } else
                    M.cyc += c->br_nt;
                break;

            /* ---- quadrant 2 ---- */
            case 0x10:  /* c.slli */
                if ((rfull & 16) || (insn & 0x1000)) goto illegal;
                if (rfull) x[rfull] <<= (insn >> 2) & 31;
                M.cyc += c->alu;
                break;
            case 0x11:  /* XW c.lhu rd', uimm(rs1') */
                if (!M.opt.xw) goto illegal;
                imm = ((insn >> 7) & 0x38) | ((insn >> 4) & 0x6);
                x[rdp] = rd16(x[rsp] + imm);
                M.cyc += c->load;
                break;
            case 0x12:  /* c.lwsp */
                if ((rfull & 16) || !rfull) goto illegal;
                imm = ((insn >> 7) & 0x20) | ((insn >> 2) & 0x1C) | ((insn << 4) & 0xC0);
                x[rfull] = rd32(x[2] + imm);
                M.cyc += c->load;
                break;
            case 0x14:  /* c.jr c.mv c.ebreak c.jalr c.add */
                if ((rfull | rs2) & 16) goto illegal;
                if (!(insn & 0x1000)) {
                    if (!rs2) {
                        if (!rfull) goto illegal;
                        npc = x[rfull] & ~1u;
                        M.cyc += c->jump;
                    } else {
                        if (rfull) x[rfull] = x[rs2];
                        M.cyc += c->alu;
                    }
                } else if (!rs2) {
                    if (!rfull) {
                        if (M.opt.ebreak_exit) {
                            cpu_stop("ebreak", 0);
                            continue;
                        }
                        exception(3, pc);
                        continue;
                    }
                    uint32_t t = x[rfull] & ~1u;
                    x[1] = npc;
                    npc = t;
                    M.cyc += c->jump;
                } else {
                    if (rfull) x[rfull] += x[rs2];
                    M.cyc += c->alu;
                }
                break;
            case 0x15:  /* XW c.sh rs2', uimm(rs1') */
                if (!M.opt.xw) goto illegal;
                imm = ((insn >> 7) & 0x38) | ((insn >> 4) & 0x6);
                M.cyc += c->store;
                wr16(x[rsp] + imm, x[rdp]);
                break;
            case 0x16:  /* c.swsp */
                if (rs2 & 16) goto illegal;
                imm = ((insn >> 7) & 0x3C) | ((insn >> 1) & 0xC0);
                M.cyc += c->store;
                wr32(x[2] + imm, x[rs2]);
                break;
            default:
                goto illegal;
            }
            M.pc = npc;
            continue;
        }

        /* -------------------------------------------- 32-bit instructions */
        insn |= ((uint32_t)p[2] | (uint32_t)p[3] << 8) << 16;
        {
            const struct ecost *c = &M.ec[fl][1];
            uint32_t npc = pc + 4;
            uint32_t rd = (insn >> 7) & 31;
            uint32_t rs1 = (insn >> 15) & 31;
            uint32_t rs2 = (insn >> 20) & 31;
            uint32_t f3 = (insn >> 12) & 7;
            uint32_t a, v;

/* RV32E: any reference to x16..x31 is an illegal instruction */
#define NEED_RD()        do { if (insn & 0x00000800) goto illegal; } while (0)
#define NEED_RD_RS1()    do { if (insn & 0x00080800) goto illegal; } while (0)
#define NEED_RS1_RS2()   do { if (insn & 0x01080000) goto illegal; } while (0)
#define NEED_ALL()       do { if (insn & 0x01080800) goto illegal; } while (0)
#define WR(r, val)       do { uint32_t v_ = (val); if (r) x[r] = v_; } while (0)

            switch (insn & 0x7F) {
            case 0x37:  /* lui */
                NEED_RD();
                WR(rd, insn & 0xFFFFF000);
                M.cyc += c->alu;
                break;
            case 0x17:  /* auipc */
                NEED_RD();
                WR(rd, pc + (insn & 0xFFFFF000));
                M.cyc += c->alu;
                break;
            case 0x6F:  /* jal */
                NEED_RD();
                a = ((insn >> 11) & 0x100000) | (insn & 0xFF000) | ((insn >> 9) & 0x800) |
                    ((insn >> 20) & 0x7FE);
                WR(rd, npc);
                npc = pc + SEXT(a, 21);
                M.cyc += c->jump;
                break;
            case 0x67:  /* jalr */
                NEED_RD_RS1();
                if (f3) goto illegal;
                a = (x[rs1] + SEXT(insn >> 20, 12)) & ~1u;
                WR(rd, npc);
                npc = a;
                M.cyc += c->jump;
                break;
            case 0x63: {  /* branches */
                NEED_RS1_RS2();
                int t;
                switch (f3) {
                case 0: t = x[rs1] == x[rs2]; break;
                case 1: t = x[rs1] != x[rs2]; break;
                case 4: t = (int32_t)x[rs1] < (int32_t)x[rs2]; break;
                case 5: t = (int32_t)x[rs1] >= (int32_t)x[rs2]; break;
                case 6: t = x[rs1] < x[rs2]; break;
                case 7: t = x[rs1] >= x[rs2]; break;
                default: goto illegal;
                }
                if (t) {
                    a = ((insn >> 19) & 0x1000) | ((insn << 4) & 0x800) |
                        ((insn >> 20) & 0x7E0) | ((insn >> 7) & 0x1E);
                    npc = pc + SEXT(a, 13);
                    M.cyc += c->br_t;
                } else
                    M.cyc += c->br_nt;
                break;
            }
            case 0x03:  /* loads */
                NEED_RD_RS1();
                a = x[rs1] + SEXT(insn >> 20, 12);
                switch (f3) {
                case 0: v = (uint32_t)(int8_t)rd8(a); break;
                case 1: v = (uint32_t)(int16_t)rd16(a); break;
                case 2: v = rd32(a); break;
                case 4: v = rd8(a); break;
                case 5: v = rd16(a); break;
                default: goto illegal;
                }
                WR(rd, v);
                M.cyc += c->load;
                break;
            case 0x23:  /* stores */
                NEED_RS1_RS2();
                a = x[rs1] + SEXT(((insn >> 20) & 0xFE0) | ((insn >> 7) & 0x1F), 12);
                M.cyc += c->store;
                switch (f3) {
                case 0: wr8(a, x[rs2]); break;
                case 1: wr16(a, x[rs2]); break;
                case 2: wr32(a, x[rs2]); break;
                default: M.cyc -= c->store; goto illegal;
                }
                break;
            case 0x13:  /* op-imm */
                NEED_RD_RS1();
                v = SEXT(insn >> 20, 12);
                a = x[rs1];
                switch (f3) {
                case 0: v = a + v; break;
                case 1:
                    if (insn >> 25) goto illegal;
                    v = a << rs2;
                    break;
                case 2: v = (int32_t)a < (int32_t)v; break;
                case 3: v = a < v; break;
                case 4: v = a ^ v; break;
                case 5:
                    if ((insn >> 25) == 0) v = a >> rs2;
                    else if ((insn >> 25) == 0x20) v = (uint32_t)((int32_t)a >> rs2);
                    else goto illegal;
                    break;
                case 6: v = a | v; break;
                default: v = a & v; break;
                }
                WR(rd, v);
                M.cyc += c->alu;
                break;
            case 0x33:  /* op */
                NEED_ALL();
                a = x[rs1];
                v = x[rs2];
                switch ((insn >> 25) << 3 | f3) {
                case 0x000: v = a + v; break;
                case 0x100: v = a - v; break;
                case 0x001: v = a << (v & 31); break;
                case 0x002: v = (int32_t)a < (int32_t)v; break;
                case 0x003: v = a < v; break;
                case 0x004: v = a ^ v; break;
                case 0x005: v = a >> (v & 31); break;
                case 0x105: v = (uint32_t)((int32_t)a >> (v & 31)); break;
                case 0x006: v = a | v; break;
                case 0x007: v = a & v; break;
                default: goto illegal;   /* includes M: the V2A has no multiplier */
                }
                WR(rd, v);
                M.cyc += c->alu;
                break;
            case 0x0F:  /* fence: no-op */
                M.cyc += c->alu;
                break;
            case 0x73:  /* system */
                if (f3 == 0) {
                    if (insn == 0x00000073) {           /* ecall */
                        exception(11, 0);
                        continue;
                    } else if (insn == 0x00100073) {    /* ebreak */
                        if (M.opt.ebreak_exit) {
                            cpu_stop("ebreak", 0);
                            continue;
                        }
                        exception(3, pc);
                        continue;
                    } else if (insn == 0x30200073) {    /* mret */
                        M.cyc += c->mret;
                        do_mret();
                        continue;
                    } else if (insn == 0x10500073) {    /* wfi */
                        M.cyc += c->alu;
                        M.sleeping = 1;
                        M.deadline = 0;
                    } else
                        goto illegal;
                } else {
                    uint32_t csr = insn >> 20;
                    uint32_t old = 0;
                    uint32_t src = (f3 & 4) ? rs1 : x[rs1 & 15];
                    int wr = (f3 & 3) == 1 || rs1 != 0;
                    if ((f3 & 3) == 0) goto illegal;
                    if (!(f3 & 4) && (rs1 & 16)) goto illegal;
                    NEED_RD();
                    if (!csr_read(csr, &old)) {
                        static int warned;
                        warn_once(&warned, "access to unimplemented CSR 0x%03x at pc=0x%08x "
                                  "(reads 0, writes ignored)", csr, pc);
                        if (M.opt.strict) goto illegal;
                    }
                    if (wr) {
                        uint32_t nv = (f3 & 3) == 1 ? src : (f3 & 3) == 2 ? (old | src)
                                                                         : (old & ~src);
                        csr_write(csr, nv);
                    }
                    WR(rd, old);
                    M.cyc += c->csr;
                }
                break;
            default:
                goto illegal;
            }
            M.pc = npc;
            continue;
        }

illegal:
        exception(2, insn);
    }
    if (M.opt.trace)
        trace_finish_line();
}

/* ---------------------------------------------------------------- reset */

void cpu_reset(void)
{
    memset(M.x, 0, sizeof M.x);
    M.pc = 0;
    M.mstatus = 0;
    M.mtvec = 0;
    M.mepc = M.mcause = M.mscratch = 0;
    M.intsyscr = 0;
    M.depth = 0;
    M.sleeping = 0;
    M.irq_latch = M.irq_active = M.irq_enable = 0;
    memset(M.iprior, 0, sizeof M.iprior);
    M.ithresdr = M.sctlr = M.vtfidr = 0;
    M.vtfaddr[0] = M.vtfaddr[1] = 0;
    memset(M.irq_req, 0, sizeof M.irq_req);
    acct_switch(CTX_FG, M.cyc);
    irq_kick();
}
