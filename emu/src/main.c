/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * ch32emu - command line, firmware loading, reports and dumps.
 */
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <termios.h>
#include <unistd.h>
#include "emu.h"

static const char *irq_names[NIRQ] = {
    [2] = "NMI", [3] = "EXC", [12] = "SysTick", [14] = "SWI", [16] = "WWDG",
    [17] = "PVD", [18] = "FLASH", [19] = "RCC", [20] = "EXTI7_0", [21] = "AWU",
    [22] = "DMA1_CH1", [23] = "DMA1_CH2", [24] = "DMA1_CH3", [25] = "DMA1_CH4",
    [26] = "DMA1_CH5", [27] = "DMA1_CH6", [28] = "DMA1_CH7", [29] = "ADC",
    [30] = "I2C1_EV", [31] = "I2C1_ER", [32] = "USART1", [33] = "SPI1",
    [34] = "TIM1_BRK", [35] = "TIM1_UP", [36] = "TIM1_TRG", [37] = "TIM1_CC",
    [38] = "TIM2" };

/* -------------------------------------------------------------- helpers */

static void die(const char *fmt, const char *arg)
{
    fprintf(stderr, "ch32emu: ");
    fprintf(stderr, fmt, arg);
    fprintf(stderr, "\n");
    exit(2);
}

/* decode C-style escapes in place; returns the new length */
static size_t unescape(char *s)
{
    char *d = s;
    for (const char *p = s; *p; p++) {
        if (*p != '\\' || !p[1]) {
            *d++ = *p;
            continue;
        }
        p++;
        switch (*p) {
        case 'r': *d++ = '\r'; break;
        case 'n': *d++ = '\n'; break;
        case 't': *d++ = '\t'; break;
        case 'b': *d++ = '\b'; break;
        case 'e': *d++ = 0x1B; break;
        case '0': *d++ = 0; break;
        case 'x': {
            char h[3] = { p[1], p[1] ? p[2] : 0, 0 };
            *d++ = (char)strtoul(h, NULL, 16);
            p += h[1] ? 2 : 1;
            break;
        }
        default: *d++ = *p; break;
        }
    }
    *d = 0;
    return (size_t)(d - s);
}

/* "@MS:rest" -> returns rest and stores MS; otherwise returns s unchanged */
static char *take_time_prefix(char *s, double *ms)
{
    if (s[0] == '@') {
        char *end;
        double v = strtod(s + 1, &end);
        if (end != s + 1 && *end == ':') {
            *ms = v;
            return end + 1;
        }
    }
    return s;
}

static uint8_t *read_file(const char *path, size_t *len)
{
    FILE *fp = fopen(path, "rb");
    if (!fp)
        die("cannot open %s", path);
    fseek(fp, 0, SEEK_END);
    long n = ftell(fp);
    fseek(fp, 0, SEEK_SET);
    uint8_t *buf = malloc((size_t)n + 1);
    if (fread(buf, 1, (size_t)n, fp) != (size_t)n)
        die("cannot read %s", path);
    fclose(fp);
    buf[n] = 0;
    *len = (size_t)n;
    return buf;
}

/* --------------------------------------------------- firmware loading */

static uint32_t le32(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }
static uint32_t le16(const uint8_t *p) { return p[0] | p[1] << 8; }

static void load_elf(const uint8_t *d, size_t n, int symbols_only, const char *path)
{
    if (n < 52 || d[4] != 1 || d[5] != 1 || le16(d + 18) != 243)
        die("%s: not a 32-bit little-endian RISC-V ELF file", path);
    uint32_t phoff = le32(d + 28), shoff = le32(d + 32);
    unsigned phentsize = le16(d + 42), phnum = le16(d + 44);
    unsigned shentsize = le16(d + 46), shnum = le16(d + 48);
    if (!symbols_only)
        for (unsigned i = 0; i < phnum; i++) {
            const uint8_t *ph = d + phoff + i * phentsize;
            if ((size_t)(ph - d) + 32 > n || le32(ph) != 1)
                continue;
            uint32_t off = le32(ph + 4), paddr = le32(ph + 12), filesz = le32(ph + 16);
            uint32_t a = paddr & ~FLASH_ALIAS;
            if (!filesz)
                continue;
            if (a >= FLASH_SIZE || filesz > FLASH_SIZE - a || off + filesz > n) {
                fprintf(stderr, "ch32emu: %s: segment at 0x%08x (+0x%x) is outside the "
                        "16K flash, skipped\n", path, paddr, filesz);
                continue;
            }
            memcpy(M.flash + a, d + off, filesz);
        }
    for (unsigned i = 0; i < shnum; i++) {
        const uint8_t *sh = d + shoff + i * shentsize;
        if ((size_t)(sh - d) + 40 > n || le32(sh + 4) != 2)
            continue;
        uint32_t symoff = le32(sh + 16), symsize = le32(sh + 20), link = le32(sh + 24);
        const uint8_t *strsh = d + shoff + link * shentsize;
        if (link >= shnum || (size_t)(strsh - d) + 40 > n)
            continue;
        uint32_t stroff = le32(strsh + 16), strsize = le32(strsh + 20);
        if (symoff + symsize > n || stroff + strsize > n)
            continue;
        for (uint32_t s = 0; s + 16 <= symsize; s += 16) {
            const uint8_t *e = d + symoff + s;
            uint32_t name = le32(e), value = le32(e + 4);
            unsigned type = e[12] & 15, shndx = le16(e + 14);
            if (!name || name >= strsize || !shndx || shndx >= 0xFF00 || type > 2)
                continue;
            const char *nm = (const char *)d + stroff + name;
            if (nm[0] == '$' || nm[0] == '.' || !nm[0])
                continue;
            sym_add(value, nm);
        }
    }
}

static void load_firmware(const char *path)
{
    size_t n;
    uint8_t *d = read_file(path, &n);
    if (n >= 4 && !memcmp(d, "\177ELF", 4)) {
        load_elf(d, n, 0, path);
    } else {
        if (n > FLASH_SIZE) {
            fprintf(stderr, "ch32emu: %s is %zu bytes, larger than the 16K flash\n", path, n);
            exit(2);
        }
        memcpy(M.flash, d, n);
    }
    free(d);
}

/* -------------------------------------------------------------- dumps */

static const uint8_t *mem_ptr(uint32_t addr)
{
    uint32_t off = addr & ~FLASH_ALIAS;
    if (off < FLASH_SIZE && (addr >> 28) == 0) return M.flash + off;
    if (addr - RAM_BASE < RAM_SIZE) return M.ram + (addr - RAM_BASE);
    if (addr - INFO_BASE < INFO_SIZE) return M.info + (addr - INFO_BASE);
    return NULL;
}

static void hexdump(FILE *fp, uint32_t addr, uint32_t len)
{
    fprintf(fp, "dump 0x%08x..0x%08x at %.3f ms:\n", addr, addr + len - 1, time_ms(M.cyc));
    for (uint32_t a = addr & ~15u; a < addr + len; a += 16) {
        char asc[17];
        fprintf(fp, "%08x:", a);
        for (int i = 0; i < 16; i++) {
            const uint8_t *p = mem_ptr(a + i);
            if (a + i < addr || a + i >= addr + len || !p) {
                fprintf(fp, "   ");
                asc[i] = ' ';
            } else {
                fprintf(fp, " %02x", *p);
                asc[i] = (*p >= 32 && *p < 127) ? (char)*p : '.';
            }
            if (i == 7)
                fputc(' ', fp);
        }
        asc[16] = 0;
        fprintf(fp, "  |%s|\n", asc);
    }
}

struct dumpreq { uint32_t addr, len; };
static struct dumpreq dumps[32];
static int ndumps;
static int dump_at_exit[32];

static int add_dump(const char *spec, double *at_ms)
{
    char *end;
    if (ndumps >= 32)
        die("too many --dump requests%s", "");
    uint32_t addr = (uint32_t)strtoul(spec, &end, 0);
    if (*end != ':' && *end != '+')
        die("bad --dump spec '%s' (want ADDR:LEN[@MS])", spec);
    uint32_t len = (uint32_t)strtoul(end + 1, &end, 0);
    *at_ms = -1;
    if (*end == '@')
        *at_ms = strtod(end + 1, &end);
    if (*end || !len)
        die("bad --dump spec '%s' (want ADDR:LEN[@MS])", spec);
    dumps[ndumps].addr = addr;
    dumps[ndumps].len = len;
    return ndumps++;
}

/* -------------------------------------------------------------- stats */

static struct {
    int frozen;
    uint64_t ctx[CTX_COUNT], count[NIRQ], max[NIRQ], lat_min[NIRQ], lat_max[NIRQ],
             lat_sum[NIRQ], lat_n[NIRQ], sleep, stall, start, end;
} snap;

static void stats_freeze(void)
{
    acct_switch(M.ctx, M.cyc);          /* flush the running context */
    memcpy(snap.ctx, M.ctx_cycles, sizeof snap.ctx);
    memcpy(snap.count, M.irq_count, sizeof snap.count);
    memcpy(snap.max, M.irq_max, sizeof snap.max);
    memcpy(snap.lat_min, M.irq_lat_min, sizeof snap.lat_min);
    memcpy(snap.lat_max, M.irq_lat_max, sizeof snap.lat_max);
    memcpy(snap.lat_sum, M.irq_lat_sum, sizeof snap.lat_sum);
    memcpy(snap.lat_n, M.irq_lat_n, sizeof snap.lat_n);
    snap.sleep = M.sleep_cycles;
    snap.stall = M.stall_cycles;
    snap.start = M.acct_start;
    snap.end = M.cyc;
    snap.frozen = 1;
}

static void stats_report(FILE *fp)
{
    if (!snap.frozen)
        stats_freeze();
    uint64_t total = snap.sleep + snap.stall;
    for (int i = 0; i < CTX_COUNT; i++)
        total += snap.ctx[i];
    if (!total)
        total = 1;
    fprintf(fp, "cpu: accounting window %.3f .. %.3f ms (%llu cycles)\n",
            time_ms(snap.start), time_ms(snap.end), (unsigned long long)total);
    fprintf(fp, "cpu:   %-18s %6.2f %%  %12llu cycles\n", "foreground",
            100.0 * snap.ctx[CTX_FG] / total, (unsigned long long)snap.ctx[CTX_FG]);
    for (int i = 0; i < NIRQ; i++) {
        if (!snap.ctx[i] && !snap.count[i])
            continue;
        char nm[32];
        snprintf(nm, sizeof nm, "irq %d %s", i, irq_names[i] ? irq_names[i] : "");
        fprintf(fp, "cpu:   %-18s %6.2f %%  %12llu cycles  %8llu entries, longest %llu "
                "cycles", nm, 100.0 * snap.ctx[i] / total, (unsigned long long)snap.ctx[i],
                (unsigned long long)snap.count[i], (unsigned long long)snap.max[i]);
        if (snap.lat_n[i])
            fprintf(fp, ", latency min/avg/max %llu/%.1f/%llu",
                    (unsigned long long)snap.lat_min[i],
                    (double)snap.lat_sum[i] / snap.lat_n[i],
                    (unsigned long long)snap.lat_max[i]);
        fprintf(fp, "\n");
    }
    if (snap.sleep)
        fprintf(fp, "cpu:   %-18s %6.2f %%  %12llu cycles\n", "sleep (WFI)",
                100.0 * snap.sleep / total, (unsigned long long)snap.sleep);
    if (snap.stall)
        fprintf(fp, "cpu:   %-18s %6.2f %%  %12llu cycles\n", "flash stall",
                100.0 * snap.stall / total, (unsigned long long)snap.stall);
}

/* ------------------------------------------------------ timed requests */

void timed_fire(int kind, int arg, const char *sarg)
{
    switch (kind) {
    case TE_STOP:
        cpu_stop(sarg ? sarg : "time limit reached", 0);
        break;
    case TE_RESET:
    case TE_WARM_RESET:
        logmsg("%s at %.3f ms (flash contents kept, %lu flash operations so far)",
               kind == TE_RESET ? "power-cycle reset" : "warm reset", time_ms(M.cyc), flash_ops);
        system_reset(kind == TE_RESET);
        break;
    case TE_DUMP:
        hexdump(stderr, dumps[arg].addr, dumps[arg].len);
        break;
    case TE_SNAP:
        if (board_write_png(sarg) == 0)
            logmsg("frame written to %s at %.3f ms", sarg, time_ms(M.cyc));
        break;
    case TE_STATS_BEGIN:
        acct_switch(M.ctx, M.cyc);
        acct_reset_window();
        break;
    case TE_STATS_END:
        stats_freeze();
        break;
    case TE_TRACE_ON:
        M.opt.trace = 1;
        M.deadline = 0;
        break;
    }
}

/* ----------------------------------------------------------- terminal */

static struct termios saved_tio;
static int tio_saved;

static void tty_restore(void)
{
    if (tio_saved)
        tcsetattr(0, TCSANOW, &saved_tio);
}

static void tty_raw(void)
{
    if (!isatty(0) || tcgetattr(0, &saved_tio))
        return;
    struct termios t = saved_tio;
    t.c_lflag &= ~(tcflag_t)(ICANON | ECHO);
    t.c_cc[VMIN] = 0;
    t.c_cc[VTIME] = 0;
    tio_saved = 1;
    atexit(tty_restore);
    tcsetattr(0, TCSANOW, &t);
}

/* --------------------------------------------------------------- usage */

static void usage(void)
{
    fputs(
"usage: ch32emu [options] firmware.bin|firmware.elf\n"
"\n"
"Simulates a CH32V003 (QingKe V2A, RV32EC) on the Olimex RVPC board.\n"
"USART1 output goes to stdout, everything else to stderr.\n"
"\n"
"run control\n"
"  --ms N               simulate N milliseconds (default 1000)\n"
"  --until STR          stop as soon as the UART output contains STR\n"
"  --expect STR         exit status 1 unless the UART output contains STR\n"
"                       (repeatable; must appear in the given order)\n"
"  --reset-at MS        power-cycle at MS: RAM lost, flash kept (repeatable)\n"
"  --warm-reset-at MS   reset at MS keeping RAM and flash (repeatable)\n"
"  --ebreak-exit        ebreak ends the simulation instead of trapping\n"
"  --strict             stop on misaligned access, unmapped access, illegal\n"
"                       instruction, bad flash programming (exit status 3)\n"
"firmware / memory\n"
"  --load-flash FILE    load a 16K flash image (after the firmware, if any)\n"
"  --save-flash FILE    write the flash contents at exit\n"
"  --save-ram FILE      write the RAM contents at exit\n"
"  --elf FILE           read symbols from FILE (for traces and reports)\n"
"  --dump ADDR:LEN[@MS] hex dump at exit, or at MS (repeatable)\n"
"  --ram-fill BYTE      RAM contents at power-on (default: pseudo-random)\n"
"UART (USART1, byte level)\n"
"  --uart-in STR        bytes to send to the chip; escapes \\r \\n \\t \\e \\xNN;\n"
"                       prefix @MS: holds the string back until MS (repeatable)\n"
"  --uart-file FILE     send a file (LF converted to CR)\n"
"  --uart-stdin         forward stdin (raw tty) to the chip, run until EOF\n"
"  --uart-out FILE      write UART output to FILE instead of stdout\n"
"  --uart-char-ms N     fixed pacing: one byte every N ms, overruns possible\n"
"                       (default: wait until the firmware polls for input)\n"
"  --uart-idle-us N     handshake pacing: TX idle time before input (200)\n"
"PS/2 keyboard\n"
"  --keys STR           type STR (scan code set 2, make/break, Shift);\n"
"                       prefix @MS: sets the start time (default 300 ms)\n"
"  --key-ms N           time per key (default 100)\n"
"  --ps2 LIST           raw bytes: [MS:]HEX,[MS:]HEX,... (times in ms)\n"
"  --ps2-clock-us N     clock period (default 80 = 12.5 kHz)\n"
"video / pins\n"
"  --png FILE           write the last complete frame as PNG at exit\n"
"  --pgm FILE           same as PGM\n"
"  --snap MS:FILE       write a PNG of the frame complete at MS (repeatable)\n"
"  --pins LIST          video=PC2,hsync=PC1,vsync=PA1,ps2clk=PD1,ps2dat=PA2,\n"
"                       buzzer=PC4 (any subset)\n"
"  --package full       no pad bonding (default j4m6: PA1+PD6, PD1+PD4+PD5)\n"
"  --pinlog FILE        CSV of every pin change (cycle,time_ns,pin,level)\n"
"  --vcd FILE           the same as a VCD waveform\n"
"reports\n"
"  --stats              CPU accounting, video timing, flash, speed\n"
"  --stats-from MS      start of the accounting window (default 0)\n"
"  --stats-to MS        end of the accounting window (default: end of run)\n"
"  --trace FILE         instruction trace ('-' = stderr)\n"
"  --trace-from MS      start tracing at MS\n"
"  --trace-count N      stop tracing after N instructions\n"
"  --quiet              no warnings\n"
"model\n"
"  --cost K=V,...       cycle model; keys: alu load store br_nt br_t jump csr\n"
"                       mret irq hpe_push hpe_pop w32 wjump wdata\n"
"  --cost-preset NAME   'calibrated' (default) or 'simple' (alu 1, load 2,\n"
"                       store 2, taken branch/jump 3, no wait-state terms)\n"
"  --no-xw              treat WCH XW compressed instructions as illegal\n"
"  --flash-nostall      flash stays readable while BSY (default: reads stall)\n"
"  --flash-ms X         duration of a program/erase operation (default 3.0)\n"
"  --flash-nonerased M  programming non-erased cells: and (default), refuse,\n"
"                       fault\n"
"  --flash-cut N        power-cycle when the N-th flash operation (half-word\n"
"                       program, page program or erase) has been done\n", stderr);
}

static const struct costs cost_calibrated = {
    .alu = 1, .load = 2, .store = 1, .br_nt = 1, .br_t = 3, .jump = 3, .csr = 1,
    .mret = 1, .irq = 1, .hpe_push = 10, .hpe_pop = 10, .w32 = 1, .wjump = 2, .wdata = 1,
};
static const struct costs cost_simple = {
    .alu = 1, .load = 2, .store = 2, .br_nt = 1, .br_t = 3, .jump = 3, .csr = 1,
    .mret = 3, .irq = 4, .hpe_push = 10, .hpe_pop = 10, .w32 = 0, .wjump = 0, .wdata = 0,
};

static void parse_costs(char *s)
{
    static const struct { const char *k; size_t off; } keys[] = {
#define K(n) { #n, offsetof(struct costs, n) }
        K(alu), K(load), K(store), K(br_nt), K(br_t), K(jump), K(csr), K(mret), K(irq),
        K(hpe_push), K(hpe_pop), K(w32), K(wjump), K(wdata),
#undef K
    };
    for (char *tok = strtok(s, ","); tok; tok = strtok(NULL, ",")) {
        char *eq = strchr(tok, '=');
        if (!eq)
            die("bad --cost item '%s'", tok);
        *eq = 0;
        size_t i;
        for (i = 0; i < sizeof keys / sizeof keys[0]; i++)
            if (!strcmp(keys[i].k, tok)) {
                *(int *)((char *)&M.cost + keys[i].off) = atoi(eq + 1);
                break;
            }
        if (i == sizeof keys / sizeof keys[0])
            die("unknown --cost key '%s'", tok);
    }
}

static void parse_pins(char *s)
{
    for (char *tok = strtok(s, ","); tok; tok = strtok(NULL, ",")) {
        char *eq = strchr(tok, '=');
        int pad = eq ? pad_parse(eq + 1) : -1;
        if (pad < 0)
            die("bad --pins item '%s'", tok);
        *eq = 0;
        if (!strcmp(tok, "video")) board.video = pad;
        else if (!strcmp(tok, "hsync")) board.hsync = pad;
        else if (!strcmp(tok, "vsync")) board.vsync = pad;
        else if (!strcmp(tok, "ps2clk")) board.ps2clk = pad;
        else if (!strcmp(tok, "ps2dat")) board.ps2dat = pad;
        else if (!strcmp(tok, "buzzer")) board.buzzer = pad;
        else die("unknown --pins name '%s'", tok);
    }
}

/* UART output is captured so --until/--expect can look at it */
static char *cap;
static size_t cap_len, cap_size;
static const char *until_str;
static FILE *uart_real_out;
static int uart_flush_each;

/* called by the USART model for every byte that has left the chip */
void host_uart_tx(uint8_t b)
{
    if (cap_len + 2 > cap_size) {
        cap_size = (cap_len + 2) * 2;
        cap = realloc(cap, cap_size);
    }
    cap[cap_len++] = b ? (char)b : ' ';             /* keep it a C string */
    cap[cap_len] = 0;
    fputc(b, uart_real_out);
    if (b == '\n' || uart_flush_each)
        fflush(uart_real_out);
    if (until_str) {
        size_t ul = strlen(until_str);
        if (cap_len >= ul && !memcmp(cap + cap_len - ul, until_str, ul))
            cpu_stop("--until string seen", 0);
    }
}

int main(int argc, char **argv)
{
    const char *fw = NULL, *png = NULL, *pgm = NULL, *load_flash = NULL;
    const char *save_flash = NULL, *save_ram = NULL, *elf = NULL, *trace_path = NULL;
    const char *expects[32];
    int nexpect = 0, want_stats = 0, use_stdin = 0;
    double run_ms = -1, key_ms = 100, stats_from = -1, stats_to = -1;

    /* requests that need the machine to exist are collected first */
    struct { int kind; double ms; char *s; } later[128];
    int nlater = 0;
    enum { L_UART = 100, L_KEYS, L_PS2, L_UARTFILE };

    M.cost = cost_calibrated;
    M.opt.xw = 1;
    M.opt.flash_stall = 1;
    M.opt.flash_ms = 3.0;
    M.opt.trace_count = -1;
    M.opt.ram_fill = -1;
    M.opt.package_j4m6 = 1;
    uart_real_out = stdout;

#define ARG() (++i < argc ? argv[i] : (die("option %s needs an argument", argv[i - 1]), ""))
#define LATER(k, t, str) do { if (nlater >= 128) die("too many requests%s", ""); \
        later[nlater].kind = (k); later[nlater].ms = (t); later[nlater++].s = (str); } while (0)

    for (int i = 1; i < argc; i++) {
        char *a = argv[i];
        if (a[0] != '-') {
            if (fw)
                die("more than one firmware file given (%s)", a);
            fw = a;
        } else if (!strcmp(a, "--help") || !strcmp(a, "-h")) {
            usage();
            return 0;
        } else if (!strcmp(a, "--ms")) run_ms = atof(ARG());
        else if (!strcmp(a, "--until")) { char *s = ARG(); unescape(s); until_str = s; }
        else if (!strcmp(a, "--expect")) {
            char *s = ARG();
            unescape(s);
            if (nexpect < 32)
                expects[nexpect++] = s;
        } else if (!strcmp(a, "--reset-at")) LATER(TE_RESET, atof(ARG()), NULL);
        else if (!strcmp(a, "--warm-reset-at")) LATER(TE_WARM_RESET, atof(ARG()), NULL);
        else if (!strcmp(a, "--ebreak-exit")) M.opt.ebreak_exit = 1;
        else if (!strcmp(a, "--strict")) M.opt.strict = 1;
        else if (!strcmp(a, "--load-flash")) load_flash = ARG();
        else if (!strcmp(a, "--save-flash")) save_flash = ARG();
        else if (!strcmp(a, "--save-ram")) save_ram = ARG();
        else if (!strcmp(a, "--elf")) elf = ARG();
        else if (!strcmp(a, "--dump")) {
            double at;
            int idx = add_dump(ARG(), &at);
            if (at >= 0)
                LATER(TE_DUMP, at, (char *)(intptr_t)idx);
            else
                dump_at_exit[idx] = 1;
        } else if (!strcmp(a, "--ram-fill")) M.opt.ram_fill = (int)strtoul(ARG(), NULL, 0) & 0xFF;
        else if (!strcmp(a, "--uart-in")) {
            double ms = 0;
            char *s = take_time_prefix(ARG(), &ms);
            LATER(L_UART, ms, s);
        } else if (!strcmp(a, "--uart-file")) LATER(L_UARTFILE, 0, ARG());
        else if (!strcmp(a, "--uart-stdin")) use_stdin = 1;
        else if (!strcmp(a, "--uart-out")) {
            uart_real_out = fopen(ARG(), "wb");
            if (!uart_real_out)
                die("cannot write %s", argv[i]);
        } else if (!strcmp(a, "--uart-char-ms")) uart_char_ms = atof(ARG());
        else if (!strcmp(a, "--uart-idle-us")) uart_idle_us = atof(ARG());
        else if (!strcmp(a, "--keys")) {
            double ms = 300;
            char *s = take_time_prefix(ARG(), &ms);
            LATER(L_KEYS, ms, s);
        } else if (!strcmp(a, "--key-ms")) key_ms = atof(ARG());
        else if (!strcmp(a, "--ps2")) LATER(L_PS2, 0, ARG());
        else if (!strcmp(a, "--ps2-clock-us")) ps2_clock_us = atof(ARG());
        else if (!strcmp(a, "--png")) png = ARG();
        else if (!strcmp(a, "--pgm")) pgm = ARG();
        else if (!strcmp(a, "--snap")) {
            char *s = ARG(), *end;
            double ms = strtod(s, &end);
            if (end == s || *end != ':')
                die("bad --snap spec '%s' (want MS:FILE)", s);
            LATER(TE_SNAP, ms, end + 1);
        } else if (!strcmp(a, "--pins")) parse_pins(ARG());
        else if (!strcmp(a, "--package")) M.opt.package_j4m6 = strcmp(ARG(), "full") != 0;
        else if (!strcmp(a, "--pinlog")) board_open_pinlog(ARG());
        else if (!strcmp(a, "--vcd")) LATER(-1, 0, ARG());
        else if (!strcmp(a, "--stats")) want_stats = 1;
        else if (!strcmp(a, "--stats-from")) stats_from = atof(ARG());
        else if (!strcmp(a, "--stats-to")) stats_to = atof(ARG());
        else if (!strcmp(a, "--trace")) trace_path = ARG();
        else if (!strcmp(a, "--trace-from")) M.opt.trace_from_ms = atof(ARG());
        else if (!strcmp(a, "--trace-count")) M.opt.trace_count = atol(ARG());
        else if (!strcmp(a, "--quiet")) M.opt.quiet = 1;
        else if (!strcmp(a, "--cost")) parse_costs(ARG());
        else if (!strcmp(a, "--cost-preset")) {
            const char *p = ARG();
            if (!strcmp(p, "simple")) M.cost = cost_simple;
            else if (!strcmp(p, "calibrated")) M.cost = cost_calibrated;
            else die("unknown cost preset '%s'", p);
        } else if (!strcmp(a, "--no-xw")) M.opt.xw = 0;
        else if (!strcmp(a, "--flash-nostall")) M.opt.flash_stall = 0;
        else if (!strcmp(a, "--flash-ms")) M.opt.flash_ms = atof(ARG());
        else if (!strcmp(a, "--flash-cut")) flash_cut_at = strtoul(ARG(), NULL, 0);
        else if (!strcmp(a, "--flash-nonerased")) {
            const char *p = ARG();
            flash_nonerased_mode = !strcmp(p, "refuse") ? 1 : !strcmp(p, "fault") ? 2 : 0;
        } else
            die("unknown option %s (try --help)", a);
    }
    if (!fw && !load_flash) {
        usage();
        return 2;
    }

    /* ---- build the machine ---- */
    memset(M.flash, 0xFF, sizeof M.flash);
    memset(M.info, 0xFF, sizeof M.info);
    M.info[0x7E0] = 16; M.info[0x7E1] = 0;              /* ESIG flash size, KB */
    static const uint8_t ob[8] = { 0xA5, 0x5A, 0xFF, 0x00, 0xFF, 0x00, 0xFF, 0x00 };
    memcpy(M.info + 0x800, ob, 8);                      /* option bytes: unprotected */
    if (fw)
        load_firmware(fw);
    if (load_flash) {
        size_t n;
        uint8_t *d = read_file(load_flash, &n);
        memcpy(M.flash, d, n > FLASH_SIZE ? FLASH_SIZE : n);
        free(d);
    }
    if (elf) {
        size_t n;
        uint8_t *d = read_file(elf, &n);
        load_elf(d, n, 1, elf);
        free(d);
    }
    for (int i = 0; i < NIRQ; i++)
        M.irq_lat_min[i] = UINT64_MAX;
    M.ctx = CTX_FG;
    M.deadline = 0;
    for (int i = 0; i < EV_N; i++)
        M.ev_when[i] = EV_NEVER;
    M.ev_min = EV_NEVER;

    board_init();
    system_reset(1);
    board_attach();

    if (trace_path) {
        M.opt.trace_fp = !strcmp(trace_path, "-") ? stderr : fopen(trace_path, "w");
        if (!M.opt.trace_fp)
            die("cannot write %s", trace_path);
        if (M.opt.trace_from_ms > 0)
            timed_add(M.opt.trace_from_ms, TE_TRACE_ON, 0, NULL);
        else
            M.opt.trace = 1;
    }

    for (int i = 0; i < nlater; i++) {
        char *s = later[i].s;
        switch (later[i].kind) {
        case -1: board_open_vcd(s); break;
        case TE_RESET: case TE_WARM_RESET:
            timed_add(later[i].ms, later[i].kind, 0, NULL);
            break;
        case TE_SNAP: timed_add(later[i].ms, TE_SNAP, 0, s); break;
        case TE_DUMP: timed_add(later[i].ms, TE_DUMP, (int)(intptr_t)s, NULL); break;
        case L_UART: {
            size_t n = unescape(s);
            uart_script_add(later[i].ms, s, n);
            break;
        }
        case L_UARTFILE: {
            size_t n;
            uint8_t *d = read_file(s, &n);
            for (size_t k = 0; k < n; k++)
                if (d[k] == '\n')
                    d[k] = '\r';
            uart_script_add(0, (char *)d, n);
            free(d);
            break;
        }
        case L_KEYS:
            unescape(s);
            ps2_queue_ascii(later[i].ms, s, key_ms);
            break;
        case L_PS2:
            for (char *tok = strtok(s, ","); tok; tok = strtok(NULL, ",")) {
                char *colon = strchr(tok, ':');
                double ms = -1;
                if (colon) {
                    ms = atof(tok);
                    tok = colon + 1;
                }
                ps2_queue_byte(ms, (int)strtoul(tok, NULL, 16));
            }
            break;
        }
    }
    ps2_start();
    if (use_stdin) {
        uart_set_stdin(1);
        uart_flush_each = 1;
        tty_raw();
    }
    if (run_ms < 0 && !use_stdin)
        run_ms = 1000;
    if (run_ms >= 0)
        timed_add(run_ms, TE_STOP, 0, NULL);
    if (stats_from > 0)
        timed_add(stats_from, TE_STATS_BEGIN, 0, NULL);
    if (stats_to > 0)
        timed_add(stats_to, TE_STATS_END, 0, NULL);

    /* ---- run ---- */
    struct timespec t0, t1;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    cpu_run();
    clock_gettime(CLOCK_MONOTONIC, &t1);
    double host = (double)(t1.tv_sec - t0.tv_sec) + (double)(t1.tv_nsec - t0.tv_nsec) / 1e9;

    if (M.opt.ebreak_exit && M.stop_reason && !strcmp(M.stop_reason, "ebreak"))
        uart_drain();
    fflush(NULL);
    tty_restore();
    tio_saved = 0;

    /* ---- reports and files ---- */
    for (int i = 0; i < ndumps; i++)
        if (dump_at_exit[i])
            hexdump(stderr, dumps[i].addr, dumps[i].len);
    if (png && board_write_png(png) == 0)
        logmsg("frame written to %s", png);
    if (pgm)
        board_write_pgm(pgm);
    if (save_flash) {
        FILE *fp = fopen(save_flash, "wb");
        if (!fp)
            die("cannot write %s", save_flash);
        fwrite(M.flash, 1, FLASH_SIZE, fp);
        fclose(fp);
    }
    if (save_ram) {
        FILE *fp = fopen(save_ram, "wb");
        if (!fp)
            die("cannot write %s", save_ram);
        fwrite(M.ram, 1, RAM_SIZE, fp);
        fclose(fp);
    }
    board_close();

    uint32_t so = 0;
    const char *sym = sym_lookup(M.pc, &so);
    if (!M.opt.quiet || M.exit_code)
        fprintf(stderr, "ch32emu: stopped: %s at %.3f ms, pc=0x%08x%s%s\n",
                M.stop_reason ? M.stop_reason : "?", time_ms(M.cyc), M.pc,
                sym ? " in " : "", sym ? sym : "");
    if (want_stats) {
        fprintf(stderr, "run: %.3f ms simulated, %llu cycles, %llu instructions; host "
                "%.3f s = %.1f M instr/s, %.2fx real time\n", time_ms(M.cyc),
                (unsigned long long)M.cyc, (unsigned long long)M.icount, host,
                host > 0 ? M.icount / host / 1e6 : 0,
                host > 0 ? time_ms(M.cyc) / 1e3 / host : 0);
        fprintf(stderr, "model: HCLK %.3f MHz, flash wait states %d; cycle costs: alu %d "
                "load %d store %d br_nt %d br_t %d jump %d csr %d mret %d irq %d hpe %d/%d "
                "w32 %d wjump %d wdata %d (a model, not a measurement)\n",
                M.hclk / 1e6, M.flash_latency, M.cost.alu, M.cost.load, M.cost.store,
                M.cost.br_nt, M.cost.br_t, M.cost.jump, M.cost.csr, M.cost.mret, M.cost.irq,
                M.cost.hpe_push, M.cost.hpe_pop, M.cost.w32, M.cost.wjump, M.cost.wdata);
        stats_report(stderr);
        board_report(stderr);
        flash_report(stderr);
        if (uart_tx_count || uart_rx_count)
            fprintf(stderr, "uart: %lu bytes sent by the chip, %lu received, %lu overruns\n",
                    uart_tx_count, uart_rx_count, uart_overruns);
        if (ps2_bytes_sent())
            fprintf(stderr, "ps2: %lu bytes sent by the keyboard\n", ps2_bytes_sent());
    }
    if (uart_script_pending() && !M.opt.quiet)
        fprintf(stderr, "ch32emu: note: not all --uart-in bytes were consumed\n");

    int rc = M.exit_code;
    const char *hay = cap ? cap : "";
    for (int i = 0; i < nexpect; i++) {
        const char *hit = strstr(hay, expects[i]);
        if (!hit) {
            fprintf(stderr, "ch32emu: EXPECT FAILED: \"%s\" not found in UART output "
                    "(in order)\n", expects[i]);
            if (!rc)
                rc = 1;
            break;
        }
        hay = hit + strlen(expects[i]);
    }
    return rc;
}
