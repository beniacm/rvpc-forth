/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * ch32emu - Olimex RVPC board level: video capture from the bit-banged
 * VGA signals, PS/2 keyboard device, buzzer listener, pin logging (CSV and
 * VCD) and a dependency-free PNG writer.
 *
 * RVPC wiring (Olimex schematic): PC1 = HSync, PA1 = VSync, PC2 = video,
 * PD1 = PS/2 clock, PA2 = PS/2 data, PC4 = buzzer.
 */
#include <stdlib.h>
#include <string.h>
#include "emu.h"

struct board_pins board = {
    .video = PAD(PORT_C, 2), .hsync = PAD(PORT_C, 1), .vsync = PAD(PORT_A, 1),
    .ps2clk = PAD(PORT_D, 1), .ps2dat = PAD(PORT_A, 2), .buzzer = PAD(PORT_C, 4),
};

static int net_video, net_hsync, net_vsync, net_buzzer;
static FILE *vcd_fp, *pinlog_fp;

/* ======================================================= video capture */

#define VW 2048         /* max cycles per line we keep */
#define VH 1200         /* max lines per frame we keep */

struct frame {
    uint8_t *pix;               /* VH * VW, 1 = video pin high */
    uint16_t len[VH];           /* line period in cycles (clamped to VW) */
    int16_t first[VH], last[VH];/* first/last lit x, -1 if blank */
    uint32_t hs_width[VH];
    int lines;
    uint64_t period;            /* frame period in cycles */
    uint32_t vs_width;          /* vsync pulse width in cycles */
    uint32_t hclk;
    int valid;
};
static struct frame fr[2], *cur = &fr[0], *done = &fr[1];

/* a sync signal whose active polarity is detected from its duty cycle */
struct syncsig {
    int level, act, known;
    uint64_t last_edge, last_start;
    uint64_t dur[2];
    uint32_t width;             /* last pulse width */
};
static struct syncsig hs = { .act = 1 }, vs = { .act = 1 };

static struct {
    int level;                  /* video pin */
    uint64_t line_start;
    int have_line;
    uint32_t pos;
    int y;
    uint64_t frame_start;
    int have_frame;
    unsigned long frames, lines_total;
    uint64_t line_min, line_max;        /* over the whole run, after 1st frame */
    uint64_t frame_min, frame_max;
} vid;

static void vid_fill(uint64_t upto_t)
{
    if (!vid.have_line || vid.y >= VH)
        return;
    uint64_t x64 = upto_t - vid.line_start;
    uint32_t x = x64 > VW ? VW : (uint32_t)x64;
    if (x > vid.pos) {
        memset(cur->pix + (size_t)vid.y * VW + vid.pos, vid.level, x - vid.pos);
        if (vid.level) {
            if (cur->first[vid.y] < 0)
                cur->first[vid.y] = (int16_t)vid.pos;
            cur->last[vid.y] = (int16_t)(x - 1);
        }
        vid.pos = x;
    }
}

static void vid_new_row(void)
{
    if (vid.y < VH) {
        cur->first[vid.y] = cur->last[vid.y] = -1;
        cur->len[vid.y] = 0;
        cur->hs_width[vid.y] = 0;
    }
}

static void vid_line_start(uint64_t t)
{
    if (vid.have_line) {
        uint64_t period = t - vid.line_start;
        vid_fill(t);
        if (vid.y < VH)
            cur->len[vid.y] = period > VW ? VW : (uint16_t)period;
        if (vid.frames >= 1) {
            if (period < vid.line_min) vid.line_min = period;
            if (period > vid.line_max) vid.line_max = period;
        }
        vid.lines_total++;
        if (vid.y < VH)
            vid.y++;
    }
    vid.have_line = 1;
    vid.line_start = t;
    vid.pos = 0;
    vid_new_row();
}

static void vid_frame_start(uint64_t t)
{
    if (vid.have_frame) {
        /* A VSync that starts together with an HSync (the RVPC case: TIM1
         * is clocked by TIM2) closes the frame on a line boundary. */
        cur->lines = vid.y;
        cur->period = t - vid.frame_start;
        cur->hclk = M.hclk;
        cur->valid = 1;
        if (vid.frames >= 1) {
            if (cur->period < vid.frame_min) vid.frame_min = cur->period;
            if (cur->period > vid.frame_max) vid.frame_max = cur->period;
        }
        vid.frames++;
        struct frame *tmp = done;
        done = cur;
        cur = tmp;
        cur->valid = 0;
    }
    if (vid.have_line && t != vid.line_start)
        vid_fill(t);
    vid.have_frame = 1;
    vid.frame_start = t;
    vid.y = 0;
    if (vid.have_line && t != vid.line_start) {
        /* frame boundary in mid-line: carry the line over, left part blank */
        memset(cur->pix, 0, vid.pos);
    }
    vid_new_row();
}

/* returns +1 on the edge that starts a sync pulse, -1 on the one ending it */
static int sync_edge(struct syncsig *s, int level, uint64_t t)
{
    if (s->known)
        s->dur[!level] = t - s->last_edge;
    s->known = 1;
    s->last_edge = t;
    s->level = level;
    if (s->dur[0] && s->dur[1])
        s->act = s->dur[1] < s->dur[0];
    if (level == s->act) {
        s->last_start = t;
        return 1;
    }
    s->width = (uint32_t)(t - s->last_start);
    return -1;
}

/* ============================================================== buzzer */

static struct {
    uint64_t last_edge;
    unsigned long edges;
    struct { uint64_t start, half_sum; unsigned n; } tone[48], curt;
    int ntones, have;
} bz;

static void bz_close(void)
{
    if (bz.have && bz.curt.n >= 4 && bz.ntones < 48)
        bz.tone[bz.ntones++] = bz.curt;
    bz.have = 0;
}

static void bz_edge(uint64_t t)
{
    bz.edges++;
    if (bz.last_edge) {
        uint64_t half = t - bz.last_edge;
        uint64_t silence = cycles_for_us(20000);
        if (half > silence) {
            bz_close();
        } else if (bz.have) {
            uint64_t avg = bz.curt.half_sum / bz.curt.n;
            uint64_t d = half > avg ? half - avg : avg - half;
            if (d * 8 > avg)
                bz_close();
        }
        if (half <= silence) {
            if (!bz.have) {
                bz.have = 1;
                bz.curt.start = bz.last_edge;
                bz.curt.half_sum = 0;
                bz.curt.n = 0;
            }
            bz.curt.half_sum += half;
            bz.curt.n++;
        }
    }
    bz.last_edge = t;
}

/* ============================================================ dispatch */

void board_net_change(int net, int level, uint64_t t)
{
    if (net == net_video) {
        vid_fill(t);
        vid.level = level;
    } else if (net == net_hsync) {
        int e = sync_edge(&hs, level, t);
        if (e > 0)
            vid_line_start(t);
        else if (vid.have_line && vid.y < VH)
            cur->hs_width[vid.y] = hs.width;
    } else if (net == net_vsync) {
        int e = sync_edge(&vs, level, t);
        if (e > 0)
            vid_frame_start(t);
        else
            cur->vs_width = vs.width;
    } else if (net == net_buzzer) {
        bz_edge(t);
    }
    if (pinlog_fp)
        fprintf(pinlog_fp, "%llu,%.0f,%s,%d\n", (unsigned long long)t,
                time_ps(t) / 1000.0, net_name(net), level);
    if (vcd_fp)
        fprintf(vcd_fp, "#%.0f\n%d%c\n", time_ps(t) / 1000.0, level, '!' + net);
}

void board_open_pinlog(const char *path)
{
    pinlog_fp = fopen(path, "w");
    if (!pinlog_fp) {
        perror(path);
        exit(2);
    }
    fprintf(pinlog_fp, "cycle,time_ns,pin,level\n");
}

void board_open_vcd(const char *path)
{
    vcd_fp = fopen(path, "w");
    if (!vcd_fp) {
        perror(path);
        exit(2);
    }
    fprintf(vcd_fp, "$timescale 1ns $end\n$scope module rvpc $end\n");
    for (int p = 0; p < 24; p++) {
        int n = pad_net(p);
        int firstpad = 1;
        for (int q = 0; q < p; q++)
            if (pad_net(q) == n)
                firstpad = 0;
        if (firstpad) {
            char nm[24];
            snprintf(nm, sizeof nm, "%s", net_name(n));
            for (char *c = nm; *c; c++)
                if (*c == '/')
                    *c = '_';
            fprintf(vcd_fp, "$var wire 1 %c %s $end\n", '!' + n, nm);
        }
    }
    fprintf(vcd_fp, "$upscope $end\n$enddefinitions $end\n");
}

void board_close(void)
{
    if (pinlog_fp) fclose(pinlog_fp);
    if (vcd_fp) fclose(vcd_fp);
    pinlog_fp = vcd_fp = NULL;
}

void board_init(void)
{
    for (int i = 0; i < 2; i++) {
        fr[i].pix = calloc(VH, VW);
        if (!fr[i].pix) {
            perror("calloc");
            exit(2);
        }
    }
    vid.line_min = vid.frame_min = UINT64_MAX;
}

/* called once the nets exist (after the first reset) */
void board_attach(void)
{
    net_video = pad_net(board.video);
    net_hsync = pad_net(board.hsync);
    net_vsync = pad_net(board.vsync);
    net_buzzer = pad_net(board.buzzer);
    /* the PS/2 lines are open-collector with pull-ups */
    net_set_pullup(board.ps2clk);
    net_set_pullup(board.ps2dat);
}

/* ============================================================== report */

static uint32_t frame_width(const struct frame *f)
{
    /* most common line period */
    static uint16_t hist[VW + 1];
    memset(hist, 0, sizeof hist);
    uint32_t best = 0;
    for (int y = 0; y < f->lines && y < VH; y++)
        if (++hist[f->len[y]] > hist[best])
            best = f->len[y];
    return best;
}

static double us_of(uint64_t cycles, uint32_t hclk)
{
    return (double)cycles * 1e6 / hclk;
}

void board_report(FILE *fp)
{
    const struct frame *f = done;
    if (f->valid && f->lines > 0) {
        uint32_t hclk = f->hclk;
        uint32_t w = frame_width(f);
        uint32_t lmin = VW, lmax = 0, hmin = ~0u, hmax = 0;
        int nlit = 0, y0 = -1, y1 = -1, x0 = VW, x1 = -1;
        int x0max = -1, x1min = VW;
        for (int y = 0; y < f->lines && y < VH; y++) {
            if (f->len[y] < lmin) lmin = f->len[y];
            if (f->len[y] > lmax) lmax = f->len[y];
            if (f->hs_width[y]) {
                if (f->hs_width[y] < hmin) hmin = f->hs_width[y];
                if (f->hs_width[y] > hmax) hmax = f->hs_width[y];
            }
            if (f->first[y] >= 0) {
                nlit++;
                if (y0 < 0) y0 = y;
                y1 = y;
                if (f->first[y] < x0) x0 = f->first[y];
                if (f->last[y] > x1) x1 = f->last[y];
                if (f->first[y] > x0max) x0max = f->first[y];
                if (f->last[y] < x1min) x1min = f->last[y];
            }
        }
        fprintf(fp, "video: %lu frames captured; figures below are for the last "
                "complete frame (HCLK %.3f MHz)\n", vid.frames, hclk / 1e6);
        fprintf(fp, "video: line period %u cycles = %.3f us = %.3f kHz (min %u, max %u "
                "in this frame)\n", w, us_of(w, hclk), hclk / 1e3 / w, lmin, lmax);
        fprintf(fp, "video: %d lines per frame, frame period %llu cycles = %.3f ms = "
                "%.3f Hz\n", f->lines, (unsigned long long)f->period,
                us_of(f->period, hclk) / 1e3, (double)hclk / f->period);
        if (hmax)
            fprintf(fp, "video: HSync pulse %u cycles = %.3f us (max %u), polarity %s\n",
                    hmin, us_of(hmin, hclk), hmax, hs.act ? "positive" : "negative");
        fprintf(fp, "video: VSync pulse %u cycles = %.3f us = %.2f lines, polarity %s\n",
                f->vs_width, us_of(f->vs_width, hclk), w ? (double)f->vs_width / w : 0,
                vs.act ? "positive" : "negative");
        if (nlit) {
            fprintf(fp, "video: lit pixels span x = %d..%d cycles after HSync start "
                    "(%.2f..%.2f us, %.1f%%..%.1f%% of the line, width %d = %.1f%%)\n",
                    x0, x1 + 1, us_of(x0, hclk), us_of(x1 + 1, hclk), 100.0 * x0 / w,
                    100.0 * (x1 + 1) / w, x1 + 1 - x0, 100.0 * (x1 + 1 - x0) / w);
            fprintf(fp, "video: lit lines y = %d..%d (%d lines), of which %d contain "
                    "pixels and %d are blank\n", y0, y1, y1 - y0 + 1, nlit,
                    y1 - y0 + 1 - nlit);
            if (x1 + 1 > (int)w)
                fprintf(fp, "video: WARNING: pixels extend past the end of the line\n");
        } else
            fprintf(fp, "video: frame is completely blank\n");
        if (vid.frames > 2)
            fprintf(fp, "video: over the run (after the first frame): line period "
                    "%llu..%llu cycles, frame period %llu..%llu cycles\n",
                    (unsigned long long)vid.line_min, (unsigned long long)vid.line_max,
                    (unsigned long long)vid.frame_min, (unsigned long long)vid.frame_max);
    } else if (vid.lines_total) {
        fprintf(fp, "video: %lu HSync pulses seen but no complete frame (no VSync?)\n",
                vid.lines_total);
    }

    bz_close();
    if (bz.edges) {
        fprintf(fp, "buzzer: %lu edges", bz.edges);
        if (bz.ntones)
            fprintf(fp, "; tones:");
        for (int i = 0; i < bz.ntones; i++) {
            double half = (double)bz.tone[i].half_sum / bz.tone[i].n;
            fprintf(fp, " %.0fHz/%.0fms@%.0fms", M.hclk / (2 * half),
                    half * bz.tone[i].n * 1e3 / M.hclk, time_ms(bz.tone[i].start));
        }
        fprintf(fp, "\n");
    }
}

/* ========================================================= PNG and PGM */

static uint32_t crc_table[256];

static uint32_t crc32_update(uint32_t c, const uint8_t *p, size_t n)
{
    if (!crc_table[1])
        for (uint32_t i = 0; i < 256; i++) {
            uint32_t k = i;
            for (int j = 0; j < 8; j++)
                k = (k & 1) ? 0xEDB88320u ^ (k >> 1) : k >> 1;
            crc_table[i] = k;
        }
    while (n--)
        c = crc_table[(c ^ *p++) & 0xFF] ^ (c >> 8);
    return c;
}

static void put32(uint8_t *p, uint32_t v)
{
    p[0] = v >> 24; p[1] = v >> 16; p[2] = v >> 8; p[3] = v;
}

static void png_chunk(FILE *fp, const char *type, const uint8_t *data, uint32_t n)
{
    uint8_t h[8];
    put32(h, n);
    memcpy(h + 4, type, 4);
    fwrite(h, 1, 8, fp);
    if (n)
        fwrite(data, 1, n, fp);
    uint32_t c = crc32_update(0xFFFFFFFFu, h + 4, 4);
    c = crc32_update(c, data, n) ^ 0xFFFFFFFFu;
    put32(h, c);
    fwrite(h, 1, 4, fp);
}

/* Grey level of one captured pixel: 3 = video on, 1 = inside a sync pulse
 * (so the blanking structure is visible), 0 = black. */
static int frame_pixel(const struct frame *f, uint32_t w, int vs_lines, int x, int y)
{
    if (x < f->len[y] && f->pix[(size_t)y * VW + x])
        return 3;
    if ((uint32_t)x < f->hs_width[y] || y < vs_lines)
        return 1;
    (void)w;
    return 0;
}

/* 2-bit greyscale PNG; the zlib stream uses stored (uncompressed) blocks,
 * so no compression library is needed. */
int board_write_png(const char *path)
{
    const struct frame *f = done;
    if (!f->valid || f->lines <= 0) {
        logmsg("no complete video frame captured; %s not written", path);
        return -1;
    }
    uint32_t w = frame_width(f), h = (uint32_t)(f->lines > VH ? VH : f->lines);
    if (w == 0)
        return -1;
    int vs_lines = (int)((f->vs_width + w / 2) / w);
    uint32_t rowb = 1 + (w + 3) / 4;
    size_t rawlen = (size_t)rowb * h;
    uint8_t *raw = calloc(1, rawlen);
    for (uint32_t y = 0; y < h; y++) {
        uint8_t *r = raw + (size_t)y * rowb + 1;        /* filter type 0 */
        for (uint32_t x = 0; x < w; x++)
            r[x >> 2] |= (uint8_t)(frame_pixel(f, w, vs_lines, (int)x, (int)y)
                                   << (6 - 2 * (x & 3)));
    }
    /* zlib: header, stored blocks of <= 65535 bytes, adler32 */
    size_t nblocks = (rawlen + 65534) / 65535;
    size_t zlen = 2 + rawlen + 5 * nblocks + 4;
    uint8_t *z = malloc(zlen), *q = z;
    *q++ = 0x78; *q++ = 0x01;
    uint32_t a = 1, b = 0;
    for (size_t off = 0; off < rawlen; off += 65535) {
        size_t n = rawlen - off > 65535 ? 65535 : rawlen - off;
        *q++ = off + n >= rawlen;
        *q++ = n & 0xFF; *q++ = n >> 8;
        *q++ = ~n & 0xFF; *q++ = (~n >> 8) & 0xFF;
        memcpy(q, raw + off, n);
        q += n;
    }
    for (size_t i = 0; i < rawlen; i++) {
        a = (a + raw[i]) % 65521;
        b = (b + a) % 65521;
    }
    put32(q, (b << 16) | a);
    q += 4;

    FILE *fp = fopen(path, "wb");
    if (!fp) {
        perror(path);
        free(raw); free(z);
        return -1;
    }
    static const uint8_t sig[8] = { 0x89, 'P', 'N', 'G', 13, 10, 26, 10 };
    fwrite(sig, 1, 8, fp);
    uint8_t ihdr[13];
    put32(ihdr, w);
    put32(ihdr + 4, h);
    ihdr[8] = 2;    /* bit depth */
    ihdr[9] = 0;    /* greyscale */
    ihdr[10] = ihdr[11] = ihdr[12] = 0;
    png_chunk(fp, "IHDR", ihdr, 13);
    png_chunk(fp, "IDAT", z, (uint32_t)(q - z));
    png_chunk(fp, "IEND", NULL, 0);
    fclose(fp);
    free(raw);
    free(z);
    return 0;
}

int board_write_pgm(const char *path)
{
    const struct frame *f = done;
    if (!f->valid || f->lines <= 0) {
        logmsg("no complete video frame captured; %s not written", path);
        return -1;
    }
    uint32_t w = frame_width(f), h = (uint32_t)(f->lines > VH ? VH : f->lines);
    int vs_lines = w ? (int)((f->vs_width + w / 2) / w) : 0;
    FILE *fp = fopen(path, "wb");
    if (!fp) {
        perror(path);
        return -1;
    }
    fprintf(fp, "P5\n%u %u\n255\n", w, h);
    for (uint32_t y = 0; y < h; y++)
        for (uint32_t x = 0; x < w; x++)
            fputc(frame_pixel(f, w, vs_lines, (int)x, (int)y) * 85, fp);
    fclose(fp);
    return 0;
}

/* ========================================================= PS/2 device */

/* The keyboard clocks out 11-bit frames: start(0), 8 data bits LSB first,
 * odd parity, stop(1).  Data changes while the clock is high and is valid
 * on the falling clock edge.  Both lines are open-collector. */
double ps2_clock_us = 80.0;     /* 12.5 kHz */
static double ps2_gap_us = 400.0;

struct ps2_item { double ms; uint8_t byte; };
static struct ps2_item *ps2_q;
static int ps2_n, ps2_cap, ps2_head;
static int ps2_phase = -1;      /* -1 idle, else 0..32 = bit*3 + step */
static uint16_t ps2_frame;
static uint64_t ps2_t0, ps2_prev_end;
static unsigned long ps2_sent;

void ps2_queue_byte(double at_ms, int byte)
{
    if (ps2_n == ps2_cap) {
        ps2_cap = ps2_cap ? ps2_cap * 2 : 64;
        ps2_q = realloc(ps2_q, (size_t)ps2_cap * sizeof *ps2_q);
    }
    ps2_q[ps2_n].ms = at_ms;
    ps2_q[ps2_n++].byte = (uint8_t)byte;
}

/* scan code set 2, US layout: ASCII -> make code, bit 8 = needs Shift */
static int ps2_lookup(int ch)
{
    static const char plain[] = "abcdefghijklmnopqrstuvwxyz0123456789`-=\\[];',./ ";
    static const uint8_t pcode[] = {
        0x1C, 0x32, 0x21, 0x23, 0x24, 0x2B, 0x34, 0x33, 0x43, 0x3B, 0x42, 0x4B, 0x3A,
        0x31, 0x44, 0x4D, 0x15, 0x2D, 0x1B, 0x2C, 0x3C, 0x2A, 0x1D, 0x22, 0x35, 0x1A,
        0x45, 0x16, 0x1E, 0x26, 0x25, 0x2E, 0x36, 0x3D, 0x3E, 0x46,
        0x0E, 0x4E, 0x55, 0x5D, 0x54, 0x5B, 0x4C, 0x52, 0x41, 0x49, 0x4A, 0x29 };
    static const char shifted[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZ)!@#$%^&*(~_+|{}:\"<>?";
    const char *p;
    switch (ch) {
    case '\r': case '\n': return 0x5A;
    case '\b': case 0x7F: return 0x66;
    case '\t': return 0x0D;
    case 0x1B: return 0x76;
    }
    if (ch && (p = strchr(plain, ch)))
        return pcode[p - plain];
    if (ch && (p = strchr(shifted, ch)))
        return pcode[p - shifted] | 0x100;
    return -1;
}

/* Type an ASCII string: make, hold, break (F0 xx), with Shift as needed. */
void ps2_queue_ascii(double at_ms, const char *s, double key_ms)
{
    double hold = key_ms * 0.4;
    for (; *s; s++, at_ms += key_ms) {
        int c = ps2_lookup((unsigned char)*s);
        if (c < 0) {
            logmsg("--keys: no scan code for character 0x%02x, skipped",
                   (unsigned char)*s);
            continue;
        }
        if (c & 0x100) {
            ps2_queue_byte(at_ms, 0x12);                /* left Shift down */
            ps2_queue_byte(at_ms + key_ms * 0.1, c & 0xFF);
        } else
            ps2_queue_byte(at_ms, c);
        ps2_queue_byte(at_ms + hold, 0xF0);
        ps2_queue_byte(-1, c & 0xFF);
        if (c & 0x100) {
            ps2_queue_byte(at_ms + hold + key_ms * 0.1, 0xF0);
            ps2_queue_byte(-1, 0x12);
        }
    }
}

/* (re)schedule the start of the next queued byte */
void ps2_start(void)
{
    if (ps2_phase >= 0)
        return;
    if (ps2_head >= ps2_n) {
        ev_set(EV_PS2, EV_NEVER);
        return;
    }
    uint64_t t = ps2_prev_end + cycles_for_us(ps2_gap_us);
    if (ps2_q[ps2_head].ms >= 0) {
        uint64_t at = cycles_at_ms(ps2_q[ps2_head].ms);
        if (at > t)
            t = at;
    }
    if (t <= M.cyc)
        t = M.cyc + 1;
    ev_set(EV_PS2, t);
}

void ps2_event(void)
{
    static int w_inhibit;
    uint64_t t = M.ev_when[EV_PS2];
    if (ps2_phase < 0) {
        if (ps2_head >= ps2_n) {
            ev_set(EV_PS2, EV_NEVER);
            return;
        }
        /* the clock may have changed since this was scheduled */
        if (ps2_q[ps2_head].ms >= 0 && cycles_at_ms(ps2_q[ps2_head].ms) > t) {
            ps2_start();
            return;
        }
        uint8_t b = ps2_q[ps2_head++].byte;
        int par = !__builtin_parity(b);                 /* odd parity */
        ps2_frame = (uint16_t)((b << 1) | (par << 9) | (1 << 10));
        ps2_phase = 0;
        ps2_t0 = t;
        if (!net_level(board.ps2clk))
            warn_once(&w_inhibit, "PS/2: clock line is held low by the MCU when the "
                      "keyboard wants to send (host inhibit is not modelled)");
    }
    int bit = ps2_phase / 3, step = ps2_phase % 3;
    int v = (ps2_frame >> bit) & 1;
    switch (step) {
    case 0: net_set_ext(board.ps2dat, v ? -1 : 0, t); break;    /* data valid */
    case 1: net_set_ext(board.ps2clk, 0, t); break;             /* falling edge */
    case 2: net_set_ext(board.ps2clk, -1, t); break;            /* release */
    }
    ps2_phase++;
    if (ps2_phase == 33) {
        net_set_ext(board.ps2dat, -1, t);
        ps2_phase = -1;
        ps2_prev_end = t;
        ps2_sent++;
        ps2_start();
        return;
    }
    static const double frac[3] = { 0.0, 0.25, 0.75 };
    bit = ps2_phase / 3;
    step = ps2_phase % 3;
    ev_set(EV_PS2, ps2_t0 + cycles_for_us((bit + frac[step]) * ps2_clock_us));
}

unsigned long ps2_bytes_sent(void)
{
    return ps2_sent;
}
