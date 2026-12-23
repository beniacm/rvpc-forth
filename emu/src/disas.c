/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * ch32emu - small RV32EC (+Zicsr, +WCH XW) disassembler for traces and
 * fault reports, and the optional symbol table loaded from an ELF file.
 */
#include <stdlib.h>
#include <string.h>
#include "emu.h"

static const char *rn[32] = {
    "zero", "ra", "sp", "gp", "tp", "t0", "t1", "t2", "s0", "s1", "a0", "a1",
    "a2", "a3", "a4", "a5", "x16", "x17", "x18", "x19", "x20", "x21", "x22",
    "x23", "x24", "x25", "x26", "x27", "x28", "x29", "x30", "x31" };

#define SX(v, bits) ((int32_t)((uint32_t)(v) << (32 - (bits))) >> (32 - (bits)))

static const char *csr_name(uint32_t n)
{
    switch (n) {
    case 0x300: return "mstatus";
    case 0x301: return "misa";
    case 0x305: return "mtvec";
    case 0x340: return "mscratch";
    case 0x341: return "mepc";
    case 0x342: return "mcause";
    case 0x804: return "intsyscr";
    case 0xF12: return "marchid";
    case 0xF13: return "mimpid";
    }
    return NULL;
}

static void dis16(char *b, size_t n, uint32_t pc, uint32_t i)
{
    const char *rdp = rn[8 + ((i >> 2) & 7)], *rsp = rn[8 + ((i >> 7) & 7)];
    const char *rd = rn[(i >> 7) & 31], *rs2 = rn[(i >> 2) & 31];
    int32_t imm6 = SX(((i >> 7) & 0x20) | ((i >> 2) & 0x1F), 6);
    uint32_t u;

    switch ((i & 3) << 3 | (i >> 13)) {
    case 0x00:
        u = ((i >> 7) & 0x30) | ((i >> 1) & 0x3C0) | ((i >> 4) & 0x4) | ((i >> 2) & 0x8);
        if (!u) snprintf(b, n, "illegal");
        else snprintf(b, n, "c.addi4spn %s,sp,%u", rdp, u);
        return;
    case 0x01: case 0x05:
        u = ((i >> 12) & 1) | ((i >> 7) & 0x18) | ((i >> 4) & 0x6);
        snprintf(b, n, "%s %s,%u(%s)", (i & 0x8000) ? "c.sb" : "c.lbu", rdp, u, rsp);
        return;
    case 0x02: case 0x06:
        u = ((i >> 7) & 0x38) | ((i >> 4) & 0x4) | ((i << 1) & 0x40);
        snprintf(b, n, "%s %s,%u(%s)", (i & 0x8000) ? "c.sw" : "c.lw", rdp, u, rsp);
        return;
    case 0x04: {
        static const char *nm[4] = { "c.lbusp", "c.lhusp", "c.sbsp", "c.shsp" };
        snprintf(b, n, "%s %s,%u(sp)", nm[(i >> 5) & 3], rdp, (i >> 7) & 0x1F);
        return;
    }
    case 0x08:
        if (((i >> 7) & 31) == 0) snprintf(b, n, "c.nop");
        else snprintf(b, n, "c.addi %s,%d", rd, imm6);
        return;
    case 0x09: case 0x0D:
        u = ((i >> 1) & 0x800) | ((i >> 7) & 0x10) | ((i >> 1) & 0x300) | ((i << 2) & 0x400) |
            ((i >> 1) & 0x40) | ((i << 1) & 0x80) | ((i >> 2) & 0xE) | ((i << 3) & 0x20);
        snprintf(b, n, "%s 0x%x", (i & 0x8000) ? "c.j" : "c.jal", pc + SX(u, 12));
        return;
    case 0x0A: snprintf(b, n, "c.li %s,%d", rd, imm6); return;
    case 0x0B:
        if (((i >> 7) & 31) == 2) {
            u = ((i >> 3) & 0x200) | ((i >> 2) & 0x10) | ((i << 1) & 0x40) |
                ((i << 4) & 0x180) | ((i << 3) & 0x20);
            snprintf(b, n, "c.addi16sp sp,%d", SX(u, 10));
        } else
            snprintf(b, n, "c.lui %s,0x%x", rd, (uint32_t)imm6 & 0xFFFFF);
        return;
    case 0x0C:
        switch ((i >> 10) & 3) {
        case 0: snprintf(b, n, "c.srli %s,%u", rsp, (i >> 2) & 31); return;
        case 1: snprintf(b, n, "c.srai %s,%u", rsp, (i >> 2) & 31); return;
        case 2: snprintf(b, n, "c.andi %s,%d", rsp, imm6); return;
        default: {
            static const char *nm[4] = { "c.sub", "c.xor", "c.or", "c.and" };
            snprintf(b, n, "%s %s,%s", nm[(i >> 5) & 3], rsp, rdp);
            return;
        }
        }
    case 0x0E: case 0x0F:
        u = ((i >> 4) & 0x100) | ((i >> 7) & 0x18) | ((i << 1) & 0xC0) | ((i >> 2) & 0x6) |
            ((i << 3) & 0x20);
        snprintf(b, n, "%s %s,0x%x", (i & 0x2000) ? "c.bnez" : "c.beqz", rsp, pc + SX(u, 9));
        return;
    case 0x10: snprintf(b, n, "c.slli %s,%u", rd, (i >> 2) & 31); return;
    case 0x11: case 0x15:
        u = ((i >> 7) & 0x38) | ((i >> 4) & 0x6);
        snprintf(b, n, "%s %s,%u(%s)", (i & 0x8000) ? "c.sh" : "c.lhu", rdp, u, rsp);
        return;
    case 0x12:
        u = ((i >> 7) & 0x20) | ((i >> 2) & 0x1C) | ((i << 4) & 0xC0);
        snprintf(b, n, "c.lwsp %s,%u(sp)", rd, u);
        return;
    case 0x14:
        if (!(i & 0x1000)) {
            if (!((i >> 2) & 31)) snprintf(b, n, "c.jr %s", rd);
            else snprintf(b, n, "c.mv %s,%s", rd, rs2);
        } else if (!((i >> 2) & 31)) {
            if (!((i >> 7) & 31)) snprintf(b, n, "c.ebreak");
            else snprintf(b, n, "c.jalr %s", rd);
        } else
            snprintf(b, n, "c.add %s,%s", rd, rs2);
        return;
    case 0x16:
        u = ((i >> 7) & 0x3C) | ((i >> 1) & 0xC0);
        snprintf(b, n, "c.swsp %s,%u(sp)", rs2, u);
        return;
    }
    snprintf(b, n, "illegal");
}

void disas(char *b, size_t n, uint32_t pc, uint32_t i)
{
    if ((i & 3) != 3) {
        dis16(b, n, pc, i & 0xFFFF);
        return;
    }
    const char *rd = rn[(i >> 7) & 31], *rs1 = rn[(i >> 15) & 31], *rs2 = rn[(i >> 20) & 31];
    uint32_t f3 = (i >> 12) & 7, u;
    int32_t imm = SX(i >> 20, 12);

    switch (i & 0x7F) {
    case 0x37: snprintf(b, n, "lui %s,0x%x", rd, i >> 12); return;
    case 0x17: snprintf(b, n, "auipc %s,0x%x", rd, i >> 12); return;
    case 0x6F:
        u = ((i >> 11) & 0x100000) | (i & 0xFF000) | ((i >> 9) & 0x800) | ((i >> 20) & 0x7FE);
        snprintf(b, n, "jal %s,0x%x", rd, pc + SX(u, 21));
        return;
    case 0x67: snprintf(b, n, "jalr %s,%d(%s)", rd, imm, rs1); return;
    case 0x63: {
        static const char *nm[8] = { "beq", "bne", "?", "?", "blt", "bge", "bltu", "bgeu" };
        u = ((i >> 19) & 0x1000) | ((i << 4) & 0x800) | ((i >> 20) & 0x7E0) | ((i >> 7) & 0x1E);
        snprintf(b, n, "%s %s,%s,0x%x", nm[f3], rs1, rs2, pc + SX(u, 13));
        return;
    }
    case 0x03: {
        static const char *nm[8] = { "lb", "lh", "lw", "?", "lbu", "lhu", "?", "?" };
        snprintf(b, n, "%s %s,%d(%s)", nm[f3], rd, imm, rs1);
        return;
    }
    case 0x23: {
        static const char *nm[8] = { "sb", "sh", "sw", "?", "?", "?", "?", "?" };
        snprintf(b, n, "%s %s,%d(%s)", nm[f3], rs2,
                 SX(((i >> 20) & 0xFE0) | ((i >> 7) & 0x1F), 12), rs1);
        return;
    }
    case 0x13: {
        static const char *nm[8] = { "addi", "slli", "slti", "sltiu", "xori", "srli",
                                     "ori", "andi" };
        if (f3 == 1 || f3 == 5)
            snprintf(b, n, "%s %s,%s,%u", (f3 == 5 && (i >> 30)) ? "srai" : nm[f3], rd, rs1,
                     (i >> 20) & 31);
        else
            snprintf(b, n, "%s %s,%s,%d", nm[f3], rd, rs1, imm);
        return;
    }
    case 0x33: {
        static const char *nm[8] = { "add", "sll", "slt", "sltu", "xor", "srl", "or", "and" };
        const char *m = nm[f3];
        if ((i >> 25) == 0x20) m = f3 == 0 ? "sub" : f3 == 5 ? "sra" : "?";
        else if ((i >> 25) == 1) m = "mul/div(unsupported)";
        snprintf(b, n, "%s %s,%s,%s", m, rd, rs1, rs2);
        return;
    }
    case 0x0F: snprintf(b, n, "fence"); return;
    case 0x73:
        if (i == 0x00000073) snprintf(b, n, "ecall");
        else if (i == 0x00100073) snprintf(b, n, "ebreak");
        else if (i == 0x30200073) snprintf(b, n, "mret");
        else if (i == 0x10500073) snprintf(b, n, "wfi");
        else if (f3) {
            static const char *nm[8] = { "?", "csrrw", "csrrs", "csrrc", "?", "csrrwi",
                                         "csrrsi", "csrrci" };
            const char *cn = csr_name(i >> 20);
            char cb[12];
            if (!cn) {
                snprintf(cb, sizeof cb, "0x%03x", i >> 20);
                cn = cb;
            }
            if (f3 & 4)
                snprintf(b, n, "%s %s,%s,%u", nm[f3], rd, cn, (i >> 15) & 31);
            else
                snprintf(b, n, "%s %s,%s,%s", nm[f3], rd, cn, rs1);
        } else
            snprintf(b, n, "illegal");
        return;
    }
    snprintf(b, n, "illegal");
}

/* ------------------------------------------------------------- symbols */

static struct sym { uint32_t addr; char *name; } *syms;
static int nsyms, capsyms, sorted;

void sym_add(uint32_t addr, const char *name)
{
    if (nsyms == capsyms) {
        capsyms = capsyms ? capsyms * 2 : 256;
        syms = realloc(syms, (size_t)capsyms * sizeof *syms);
    }
    syms[nsyms].addr = addr;
    syms[nsyms].name = strdup(name);
    nsyms++;
    sorted = 0;
}

static int sym_cmp(const void *a, const void *b)
{
    uint32_t x = ((const struct sym *)a)->addr, y = ((const struct sym *)b)->addr;
    return x < y ? -1 : x > y;
}

/* nearest symbol at or below addr (code addresses only) */
const char *sym_lookup(uint32_t addr, uint32_t *off)
{
    if (!nsyms)
        return NULL;
    if (!sorted) {
        qsort(syms, (size_t)nsyms, sizeof *syms, sym_cmp);
        sorted = 1;
    }
    addr &= ~FLASH_ALIAS;
    int lo = 0, hi = nsyms - 1, best = -1;
    while (lo <= hi) {
        int mid = (lo + hi) / 2;
        if (syms[mid].addr <= addr) {
            best = mid;
            lo = mid + 1;
        } else
            hi = mid - 1;
    }
    if (best < 0 || addr - syms[best].addr > 0x1000)
        return NULL;
    if (off)
        *off = addr - syms[best].addr;
    return syms[best].name;
}
