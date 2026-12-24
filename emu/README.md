# ch32emu - a CH32V003 / Olimex RVPC simulator

`ch32emu` runs CH32V003 firmware images on Linux: the QingKe V2A core
(RV32EC + Zicsr + the WCH "XW" compressed instructions), its interrupt
controller with hardware stacking and nesting, and the peripherals the RVPC
board uses (clock tree, GPIO, EXTI, two timers, SysTick, USART1, flash
controller), plus the board around the chip: a VGA "monitor" that turns the
pin activity into PNG pictures and timing figures, a PS/2 keyboard, the
buzzer pin, a UART console.

It is one C program without dependencies beyond libc. Licence:
GPL-3.0-or-later.

    make            # builds ./ch32emu
    make test       # the two oracle tests and the self test (about 3 s)

The simulator is a model built from the WCH manuals and from the behaviour
of two real firmware images. Where the manuals are silent it guesses; all
guesses are listed at the end of this file. **Cycle counts in particular are
a model, calibrated by plausibility, not measured on silicon.**

## Quick start

    # eForth on the UART: type at it
    ./ch32emu ../refs/RV003eForth/RV003eForth.bin --uart-stdin

    # the same, scripted; exit status 1 if the answer is not there
    ./ch32emu ../refs/RV003eForth/RV003eForth.bin --ms 1500 \
        --uart-in '1 2 + .\r' --expect '3 ok'

    # RVMON on the RVPC: type on the PS/2 keyboard, look at the screen
    ./ch32emu ../refs/RVPC/SOFTWARE/Demo-RVMON/RVPC-RVMON.bin --ms 1500 \
        --keys '@400:1234ABCD' --png out/frame.png --stats

USART1 output goes to stdout; warnings, reports and dumps go to stderr.
`./ch32emu --help` lists every option. The important ones:

| Option | Meaning |
| --- | --- |
| `fw.bin` / `fw.elf` | raw image loaded at 0x0, or an ELF file (segments + symbols) |
| `--ms N` | run for N ms of simulated time (default 1000) |
| `--uart-in STR` | bytes for the chip's RX; escapes `\r \n \t \e \xNN`; `@MS:` prefix holds the string back until that time; repeatable |
| `--uart-stdin` | interactive console (raw tty) |
| `--until STR`, `--expect STR` | stop at / require a string in the UART output |
| `--keys STR` | type on the PS/2 keyboard (set 2 make/break codes, Shift handled), `@MS:` prefix for the start time, `--key-ms` per key |
| `--ps2 LIST` | raw scan code bytes, `[MS:]HEX,...` |
| `--png FILE`, `--snap MS:FILE` | last complete video frame at exit / at a given time |
| `--stats`, `--stats-from MS`, `--stats-to MS` | CPU accounting, video timing, flash and UART counters, simulator speed |
| `--reset-at MS`, `--warm-reset-at MS` | power cycle (RAM lost) or reset (RAM kept); flash is kept in both |
| `--save-flash F`, `--load-flash F`, `--save-ram F` | memory images |
| `--dump ADDR:LEN[@MS]` | hex dump at exit or at a time (flash, RAM, info area) |
| `--trace FILE`, `--trace-from MS`, `--trace-count N` | instruction trace with cycle stamps, register changes, interrupt entry/exit |
| `--strict` | stop (exit status 3) with PC and register dump on misaligned or unmapped access, illegal instruction, access to an unmodelled register, bad flash programming |
| `--pinlog F`, `--vcd F` | every pin change with its cycle stamp, as CSV or VCD |
| `--cost K=V,...`, `--cost-preset simple` | change the cycle model |
| `--flash-nostall`, `--flash-ms X`, `--flash-nonerased and\|refuse\|fault` | flash controller variants |
| `--flash-cut N` | power-cycle right after the N-th flash operation (program or erase) has been done |
| `--ebreak-exit` | `ebreak` ends the run (handy for test programs) |

Exit status: 0 normal, 1 an `--expect` string is missing, 2 usage error,
3 strict-mode fault.

## What is modelled

**CPU.** RV32E (x16..x31 are illegal), all of RV32C for RV32, Zicsr, `mret`,
`wfi`, `ecall`, `ebreak`. No M extension (the chip has none). The XW
instructions `c.lbu c.lhu c.sb c.sh c.lbusp c.lhusp c.sbsp c.shsp` are
decoded because WCH's compiler emits them (RVMON is full of them);
`--no-xw` makes them illegal. CSRs: mstatus, misa, mtvec, mscratch, mepc,
mcause, marchid/mimpid, INTSYSCR (0x804).

**Interrupts (QingKe V2 manual).** PFIC at 0xE000E000 with enable, pending,
active, priority and threshold registers, VTF, software reset; mtvec modes
(bit 0 vectored, bit 1 table of absolute addresses); hardware prologue/
epilogue (x1, x5-x7, x10-x15 pushed, SP moves by 48, popped by `mret`);
two nesting levels with the pre-emption bit of the priority byte.

**Peripherals**, all driven by events on the cycle counter (nothing is
ticked per instruction): RCC (HSI/PLL, HPRE, peripheral clock gates and
resets), AFIO (TIM1/TIM2/USART1 remap, EXTI source selection), GPIOA/C/D,
EXTI, TIM1 and TIM2 (prescaler, auto-reload with preload, four compare
channels, output-compare and PWM modes on the pins including remaps, update
and compare interrupts, TIM1 as a slave clocked by TIM2's TRGO and vice
versa), SysTick, USART1 (byte level), the flash controller (unlock keys,
half-word programming, 64-byte fast page erase and program, 1K and mass
erase, BSY/EOP, about 3 ms per operation, "only erased cells can be
programmed"). Accesses to registers that are not modelled are logged once
and otherwise ignored (`--strict` stops there).

**Board.** The SOP-8 CH32V003J4M6 bonds several pads to one pin; the
simulator knows that PA1 and PD6 are one net and PD1, PD4 and PD5 another
(`--package full` disables this) and warns about contention. RVPC wiring:
PC1 HSync, PA1 VSync, PC2 video, PA2 PS/2 data, PD1 PS/2 clock, PC4 buzzer
(`--pins` changes it).

### Video capture

The capture listens to HSync, VSync and the video pin. A PNG has one pixel
per CPU cycle horizontally (so 1028 pixels for a 1028-cycle line) and one
row per scan line; white is the video pin high, dark grey marks the sync
pulses. `tools/pngzoom.py` crops and enlarges a region. `--stats` prints
line period, lines per frame, frame rate, sync widths and polarity, and
where the lit pixels sit in the line.

### UART pacing

By default input bytes are handed over "politely": a byte is delivered when
the firmware polls the status register with nothing pending, the
transmitter has been idle for 200 us, and at least one frame time has
passed since the previous byte. That makes scripted sessions with polling
firmware reliable without choosing delays. `--uart-char-ms N` switches to
fixed pacing, where overruns happen as on a real line.

### CPU accounting

Every cycle is charged to the foreground or to the interrupt handler that
is running (nested handlers are charged separately); `--stats` prints the
shares over the accounting window, the number of entries, the longest
handler and the interrupt latency (request to entry). Time spent in `wfi`
and stalled on the flash is listed separately.

## The cycle model

One simulated cycle is one HCLK cycle. Each instruction class has a fixed
cost; with flash wait states (FLASH_ACTLR.LATENCY, 1 at 48 MHz) code running
from flash pays extra per 32-bit instruction and per taken control transfer.
Code in RAM never pays wait-state terms.

| `--cost` key | default | meaning |
| --- | --- | --- |
| `alu` | 1 | register/immediate operations |
| `load` | 2 | loads |
| `store` | 1 | stores |
| `br_nt` | 1 | branch not taken |
| `br_t`, `jump` | 3 | branch taken, jal/jalr/c.j/c.jr |
| `csr` | 1 | CSR access |
| `mret` | 1 | mret, before the pops |
| `irq` | 1 | interrupt recognition, before vector fetch and pushes |
| `hpe_push`, `hpe_pop` | 10 | hardware stacking of ten registers |
| `w32` | 1 | extra per wait state for a 32-bit instruction |
| `wjump` | 2 | extra per wait state for a taken branch/jump, mret, interrupt entry |
| `wdata` | 1 | extra per wait state for a data read from flash |

At 48 MHz from flash this gives: 16-bit ALU or store 1 cycle, 16-bit load
2, any 32-bit instruction one more, taken `c.bnez` 5, taken 32-bit branch
or `jal` 6, interrupt entry 14 cycles from the request to the first handler
instruction, `mret` 14 cycles.

`--cost-preset simple` is the flat textbook model (alu 1, load 2, store 2,
taken branch/jump 3, no wait-state terms).

### How the defaults were chosen - calibration by plausibility

Nobody measured a chip. The numbers come from three arguments, all based on
the RVMON VGA code (800x600@75 timing, 23 text columns, written and tuned
on real hardware by its author):

1. *Pixel loop.* A pixel is `and` (32-bit) + `c.sw` + `c.srli`; a column is
   eight of them plus a `c.lw`. 23 columns must fit the visible 76 % of a
   line (about 776 of 1028 cycles), 24 would not have fitted or the author
   would have used them: a column is 33..34 cycles, a pixel 4. That fixes
   "16-bit 1 cycle, 32-bit 2 cycles, load 2" (or an equivalent split).
2. *Delay loop.* `c.addi; c.bnez` taken is assumed to take 6 cycles at
   48 MHz. This is the author's recollection of delay-loop timings in
   other CH32V003 projects, not something that could be checked here.
3. *The handler must fit.* On a normal scan line the HSync handler runs
   from one HSync almost to the next. With "natural" overheads it came out
   a few cycles longer than the 1028-cycle line, which would shear the
   picture. The interrupt entry/exit overheads (`irq`, `mret`, `hpe_*`,
   28 cycles in total) were therefore trimmed until the handler takes 1024
   cycles. Only their sum is constrained, the split is arbitrary, and the
   real sum may well be smaller.

What this means in practice: relative costs inside straight-line code are
probably about right; absolute interrupt latency and taken-branch costs
could each be off by a cycle or two, which moves the picture horizontally
by tens of cycles and the foreground share of RVMON by several percent
(17.7 % with the defaults, 22.6 % if taken branches cost two cycles less,
25.7 % with `--cost-preset simple`).

### What RVMON does in the model

Measured with the defaults (`make test` prints these):

* Line period **1028 cycles = 21.417 us = 46.69 kHz**, **626 lines**, frame
  rate **74.59 Hz**. Not 1024 / 625 / 75: the firmware writes the periods
  themselves (256 timer ticks, 625 lines) into the auto-reload registers,
  and a timer counts ARR+1 ticks.
* HSync 72 cycles (1.5 us), VSync 2 lines, both positive.
* The handler is entered typically 0..5 cycles after HSync starts (the
  instruction in progress has to finish), the first pixel slot starts 222 cycles after
  entry, the 23 columns take 759 cycles (73.8 % of the line), video is
  blanked at 979 and the handler has returned after 1024 cycles.
* That latency jitter is visible: repeated scan lines are offset by up to
  4 cycles (one pixel), 1.6 on average. Text is legible, columns are
  straight but not razor sharp.
* Every fourth scan line the handler also prepares the glyph bits of the
  next text line and takes about 1620 cycles - longer than a line. The
  update flag is cleared at the end of the handler, so the HSync interrupt
  that arrived meanwhile is lost and that scan line stays black: each glyph
  row is drawn on 3 of its 4 scan lines. No cost model can avoid this (the
  preparation alone is about 400 instructions); "every scan line finishes
  before the next HSync" holds for the three drawn lines only.
* CPU share at the idle prompt: **foreground 17.7 %**, TIM2 (HSync) handler
  82.3 %, TIM1 0.01 %; while typing, the keyboard interrupt takes 0.07 %.

## Tests

`make test` runs `tests/run_tests.sh`:

1. **RV003eForth** boots, prints its banner, answers `1 2 + .` with `3 ok`,
   compiles `: SQ DUP * ;` into flash, prints 49 for `7 SQ .`, survives a
   power cycle with the flash kept (in one run with `--reset-at` and across
   two runs with `--save-flash`/`--load-flash`), also with `--flash-nostall`
   and under `--strict`.
   Note: the word is found again after reset only if `' HI APP!` was
   executed before; that word writes the dictionary pointers to flash.
   Without it this eForth restores LAST/CONTEXT from flash at boot and
   answers `SQ?` although the code of SQ is still there. This follows from
   its source (COLD copies UZERO to the user area) and is reported by the
   test as an INFO line.
2. **RVPC-RVMON** runs for 1.5 s; a PNG of the start-up screen and one after
   typing `1234ABCD` are written to `out/`; the timing figures above, the
   screen memory and the two frames are checked (`tests/check_frames.py`).
3. **Self test** (`tests/selftest.S`, assembled copy in `tests/selftest.bin`,
   rebuild with `make selftest-bin`): hardware stacking with a nested
   interrupt, SysTick and software interrupts, USART receive interrupt, XW
   instructions, flash fast page erase/program, fault handling with and
   without `--strict`. It checks the simulator against my reading of the
   manuals, not against a chip.

## Guesses

Things the documentation at hand does not settle; each is a decision made
for the model and may differ from the chip.

* The whole cycle model (see above).
* PFIC pending logic: a request is latched on its rising edge and the latch
  is cleared on entry; a request line that is still high after `mret`
  re-enters at once (level sensitive); a second event that arrives while
  the flag is still set and is then cleared by the handler is lost (as on
  an NVIC).
* Nested interrupts: the core keeps mepc/mcause of the outer level and
  restores them on the inner `mret`.
* Exceptions vector through table entry 3 and use hardware stacking like
  interrupts.
* XW encodings were derived from the RVMON binary and its C source. The two
  SP-relative loads (`c.lbusp`, `c.lhusp`) never occur there and were
  filled in by symmetry with the stores.
* Misaligned `lw`/`sw`/`lh`/`sh` work by default with a warning; the
  RV003eForth source says the real chip traps. `--strict` stops there.
* Flash: programming a cell that is not erased ANDs the bits and warns
  (`--flash-nonerased` selects refuse or fault instead); programming works
  only through the 0x08000000 alias; every operation takes `--flash-ms`
  (3 ms, datasheet 2.4..3.1); while BSY, the CPU stalls as soon as it
  touches the flash (fetch or data) - `--flash-nostall` keeps the flash
  readable instead.
* A peripheral whose RCC clock enable is off ignores writes and reads 0.
* HSE never becomes ready (the RVPC uses the crystal pins for other things).
* System information bytes that are not known read 0xFF.
* RAM contents after power-on are pseudo-random (`--ram-fill` sets a byte).
* Pad bonding of the SOP-8 package as read from the datasheet pin table.

## Known gaps

* No ADC, I2C, SPI, DMA, watchdogs, PWR/standby/AWU, OPA, option-byte
  programming, debug module. Their registers are plain storage with a
  once-only warning.
* Timers: up-counting edge-aligned only; no input capture, encoder, one-
  pulse, repetition counter, dead time or break. Slave mode: external
  clock mode 1 from the other timer's TRGO only.
* USART1 is modelled at byte level: no waveform on PD5/PD6, no parity or
  framing errors, timing from BRR only.
* The PS/2 keyboard only talks (device to host, 12.5 kHz clock by
  default); host-to-device commands are not answered, a host holding the
  clock low gets a warning.
* `wfi` sleeps until an enabled interrupt is pending; WFE and deep sleep
  are not distinguished.
* One machine mode only; no PMP, no user mode.
* The video capture assumes one HSync per line and digital video; it does
  not emulate what a particular monitor would make of marginal timing.
