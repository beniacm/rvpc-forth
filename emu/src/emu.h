/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * ch32emu - host-side simulator for the WCH CH32V003 as used on the
 * Olimex RVPC board.  Shared declarations.
 *
 * This program is free software: you can redistribute it and/or modify it
 * under the terms of the GNU General Public License as published by the
 * Free Software Foundation, either version 3 of the License, or (at your
 * option) any later version.  It is distributed WITHOUT ANY WARRANTY.
 */
#ifndef EMU_H
#define EMU_H

#include <stdint.h>
#include <stdio.h>
#include <stddef.h>

#define likely(x)   __builtin_expect(!!(x), 1)
#define unlikely(x) __builtin_expect(!!(x), 0)

/* ---------------------------------------------------------------- memory */

#define FLASH_SIZE   0x4000u        /* 16 KB, at 0x00000000 and 0x08000000 */
#define FLASH_ALIAS  0x08000000u
#define FLASH_PAGE   64u
#define RAM_BASE     0x20000000u
#define RAM_SIZE     0x800u         /* 2 KB */
#define INFO_BASE    0x1FFFF000u    /* boot code, vendor bytes, option bytes */
#define INFO_SIZE    0x840u

/* ------------------------------------------------------------ interrupts */

enum {
    IRQ_NMI = 2, IRQ_EXC = 3, IRQ_SYSTICK = 12, IRQ_SW = 14,
    IRQ_WWDG = 16, IRQ_PVD = 17, IRQ_FLASH = 18, IRQ_RCC = 19,
    IRQ_EXTI7_0 = 20, IRQ_AWU = 21,
    IRQ_USART1 = 32, IRQ_SPI1 = 33,
    IRQ_TIM1_BRK = 34, IRQ_TIM1_UP = 35, IRQ_TIM1_TRG = 36, IRQ_TIM1_CC = 37,
    IRQ_TIM2 = 38,
    NIRQ = 64                       /* we keep 64 lines in one 64-bit mask */
};

/* Accounting contexts: 0..NIRQ-1 = inside that handler, CTX_FG = foreground */
#define CTX_FG     NIRQ
#define CTX_COUNT  (NIRQ + 1)

/* -------------------------------------------------------------- events */

/* Peripherals never tick per instruction.  Each event source owns one slot
 * holding the cycle at which it next needs service (EV_NEVER if idle). */
enum { EV_TIM1, EV_TIM2, EV_STK, EV_UTX, EV_URX, EV_FLASH, EV_PS2, EV_TIMED,
       EV_N };
#define EV_NEVER UINT64_MAX

/* ---------------------------------------------------------- cycle model */

/* THIS IS A MODEL, NOT A MEASUREMENT.  The exact timing of the QingKe V2A
 * is not published.  All numbers are configurable (--cost).  See README. */
struct costs {
    int alu;        /* register/immediate arithmetic, also lui, c.mv, ...  */
    int load;       /* lb/lh/lw and compressed forms                        */
    int store;      /* sb/sh/sw and compressed forms                        */
    int br_nt;      /* conditional branch, not taken                        */
    int br_t;       /* conditional branch, taken                            */
    int jump;       /* jal/jalr/c.j/c.jr/...                                */
    int csr;        /* csr*                                                 */
    int mret;       /* mret (without hardware epilogue)                     */
    int irq;        /* interrupt/exception entry (without hw prologue)      */
    int hpe_push;   /* hardware prologue: save 10 registers                 */
    int hpe_pop;    /* hardware epilogue: restore 10 registers              */
    int w32;        /* extra per 32-bit instruction, per flash wait state   */
    int wjump;      /* extra per taken branch/jump/irq, per flash wait state*/
    int wdata;      /* extra per data read from flash, per flash wait state */
};

/* Effective per-instruction costs, [code in flash?][32-bit instruction?] */
struct ecost { uint8_t alu, load, store, br_nt, br_t, jump, csr, mret; };

/* -------------------------------------------------------------- options */

struct options {
    int strict;             /* stop on misaligned/unmapped/illegal          */
    int xw;                 /* WCH XW compressed byte/half extension        */
    int flash_stall;        /* flash reads stall while BSY (STM32-like)     */
    double flash_ms;        /* duration of one program/erase operation      */
    int trace;              /* instruction trace enabled                    */
    double trace_from_ms;
    long trace_count;       /* max lines, <0 = unlimited                    */
    FILE *trace_fp;
    int ebreak_exit;        /* ebreak stops the simulation                  */
    int quiet;              /* suppress warnings                            */
    int ram_fill;           /* -1 = pseudo-random, else byte                */
    int package_j4m6;       /* 8-pin bonding: PA1+PD6, PD1+PD4+PD5          */
};

/* ---------------------------------------------------------------- state */

struct machine {
    /* CPU */
    uint32_t x[16];
    uint32_t pc;
    uint32_t mstatus, mtvec, mepc, mcause, mscratch, intsyscr;
    uint64_t cyc;           /* HCLK cycles since power-on                   */
    uint64_t deadline;      /* run fast path while cyc < deadline           */
    uint64_t icount;        /* instructions executed                        */
    int stop;               /* nonzero: leave the run loop                  */
    const char *stop_reason;
    int exit_code;
    int sleeping;           /* in WFI                                       */
    int irq_check;          /* interrupt state changed, re-evaluate         */

    /* interrupt nesting (hidden hardware state) */
    int depth;
    struct { uint32_t mepc, mcause; int irq; } nest[4];

    /* PFIC */
    uint64_t irq_line;      /* level of each peripheral request line        */
    uint64_t irq_latch;     /* latched pending bits                         */
    uint64_t irq_enable;
    uint64_t irq_active;
    uint8_t  iprior[NIRQ];
    uint32_t ithresdr, sctlr, vtfidr, vtfaddr[2];

    /* memory */
    uint8_t flash[FLASH_SIZE + 8];
    uint8_t ram[RAM_SIZE + 8];
    uint8_t info[INFO_SIZE];

    /* clock / time base: time_ps = tb_ps + (cyc - tb_cyc) * 1e12 / hclk */
    uint32_t hclk;          /* Hz */
    uint64_t tb_cyc;
    double   tb_ps;
    int flash_latency;      /* FLASH_ACTLR wait states                      */

    /* cycle model */
    struct costs cost;
    struct ecost ec[2][2];
    int irq_entry_cost, wdata_cost;

    /* events */
    uint64_t ev_when[EV_N];
    uint64_t ev_min;

    /* flash controller: an erase/program operation is in progress */
    int flash_busy;

    /* accounting */
    int ctx;                        /* current context                      */
    uint64_t ctx_since;             /* cycle at which ctx became current    */
    uint64_t ctx_cycles[CTX_COUNT];
    uint64_t irq_count[NIRQ];
    uint64_t irq_max[NIRQ];         /* longest single stay (inclusive)      */
    uint64_t irq_enter[NIRQ];
    uint64_t irq_req[NIRQ];         /* cycle the request line rose          */
    uint64_t irq_lat_min[NIRQ], irq_lat_max[NIRQ], irq_lat_sum[NIRQ],
             irq_lat_n[NIRQ];
    uint64_t sleep_cycles, stall_cycles;
    uint64_t acct_start;            /* window start cycle                   */

    struct options opt;
};

extern struct machine M;

/* ------------------------------------------------------------- cpu.c */
void cpu_reset(void);
void cpu_run(void);
void cpu_recalc_costs(void);
void cpu_stop(const char *reason, int code);
void cpu_fault(const char *what, uint32_t addr);
void cpu_dump_regs(FILE *fp);
void acct_switch(int newctx, uint64_t now);
void acct_reset_window(void);
static inline void irq_kick(void) { M.irq_check = 1; M.deadline = 0; }

/* ----------------------------------------------------------- periph.c */
uint32_t bus_read(uint32_t addr, int size);
void     bus_write(uint32_t addr, int size, uint32_t val);
void periph_reset(int power_on);
void events_run(void);                  /* service all events due <= M.cyc */
void events_sync(void);                 /* same, but peripherals only */
int  periph_take_reset_request(void);
void cpu_flash_data_stall(void);
extern int flash_nonerased_mode;        /* 0 = AND, 1 = refuse, 2 = fault */
extern unsigned long flash_cut_at;      /* power cycle after this many flash operations */
extern unsigned long flash_ops;         /* flash operations so far */
void ev_set(int id, uint64_t when);
void pfic_set_line(int irq, int level);
void clock_changed(void);
double time_ps(uint64_t cyc);
double time_ms(uint64_t cyc);
uint64_t cycles_at_ms(double ms);
uint64_t cycles_for_us(double us);
void warn_once(int *flag, const char *fmt, ...)
    __attribute__((format(printf, 2, 3)));
void logmsg(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
void system_reset(int power_cycle);
void flash_report(FILE *fp);

/* GPIO pads are numbered port*8+pin with port 0=A, 1=C, 2=D */
#define PAD(port, pin) ((port) * 8 + (pin))
enum { PORT_A, PORT_C, PORT_D };
int  pad_parse(const char *name);       /* "PC2" -> pad number, -1 on error */
const char *pad_name(int pad);
void gpio_af_changed(int pad, uint64_t t);  /* an AF output driving pad changed */
void net_set_ext(int pad, int drive, uint64_t t); /* drive: 0, 1, or -1 = hi-Z */
void net_set_pullup(int pad);
int  net_level(int pad);
int  pad_net(int pad);
const char *net_name(int net);

/* USART host side */
void uart_script_add(double not_before_ms, const char *bytes, size_t n);
void uart_set_stdin(int on);
void uart_drain(void);
void host_uart_tx(uint8_t b);               /* in main.c */
extern double uart_idle_us, uart_char_ms;
extern unsigned long uart_tx_count, uart_rx_count, uart_overruns;
int  uart_script_pending(void);

/* timed (absolute time) events */
enum { TE_STOP, TE_RESET, TE_WARM_RESET, TE_DUMP, TE_SNAP, TE_STATS_BEGIN,
       TE_STATS_END, TE_TRACE_ON };
void timed_add(double ms, int kind, int arg, const char *sarg);
void timed_fire(int kind, int arg, const char *sarg);   /* in main.c */

/* ------------------------------------------------------------ board.c */
struct board_pins { int video, hsync, vsync, ps2clk, ps2dat, buzzer; };
extern struct board_pins board;
void board_init(void);
void board_net_change(int net, int level, uint64_t t);
void board_report(FILE *fp);
int  board_write_png(const char *path);
int  board_write_pgm(const char *path);
void board_open_vcd(const char *path);
void board_open_pinlog(const char *path);
void board_close(void);
/* PS/2 device */
void ps2_queue_byte(double at_ms, int byte);    /* at_ms < 0: right after previous */
void ps2_queue_ascii(double at_ms, const char *s, double key_ms);
void ps2_event(void);
void ps2_start(void);
unsigned long ps2_bytes_sent(void);
void board_attach(void);
extern double ps2_clock_us;

/* ------------------------------------------------------------ disas.c */
void disas(char *buf, size_t n, uint32_t pc, uint32_t insn);
void sym_add(uint32_t addr, const char *name);
const char *sym_lookup(uint32_t addr, uint32_t *off);

#endif
