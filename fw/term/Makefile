# Makefile - RVPC terminal proof-of-concept firmware (CH32V003, RV32EC)
#
#   make                         default build: MODE=31 PIX=unrolled
#   make MODE=23 PIX=looped      one of the other combinations
#   make all4                    all four combinations, with size reports
#   make sizes                   the four size reports again (after all4)
#   make sim                     run the build in the simulator (../../emu/ch32emu) and
#                                check picture, sync, keyboard, flash, timing; pass/fail
#   make sim4                    the same for all four combinations
#   make sim SIMOPT="--only idle,typing -v"    some of the scenarios, see tools/simcheck.py
#   make EXTRA=-DVID_CURSOR_ULINE=1 ...   other options, see rvpc.inc section 1
#                                (-DTERM_GFX=0: no graphics glyphs, -DSND_BEEP=0: no buzzer)
#   make font                    regenerate font.inc from Olimex's chardefs.h
#   make gfx                     regenerate gfx.inc (graphics glyphs, tools/mkgfx.py)
#   make clean
#
#   MODE = 31   31x18 characters, 56 Hz   (Olimex VGA_MODE_31x18_56Hz)
#          23   23x18 characters, 75 Hz   (Olimex VGA_MODE_23x18_75Hz)
#   PIX  = unrolled   Olimex's pixel code, one copy per column (64 bytes each)
#          looped     VID_LOOP_CELLS copies, looped (smaller; widens some character gaps)
#
# Output in build/<MODE>-<PIX>/: term.elf  term.bin  term.lst  term.map  term.size,
# and sim/ (pictures and logs of "make sim").
#
# Nothing here flashes a board.  term.bin is the raw image for address 0
# (flash alias 0x08000000).
#
# GPL-3.0-only, see main.S.

MODE ?= 31
PIX  ?= unrolled

CROSS   ?= riscv64-linux-gnu-
CC      := $(CROSS)gcc
LD      := $(CROSS)ld
OBJCOPY := $(CROSS)objcopy
OBJDUMP := $(CROSS)objdump
SIZE    := $(CROSS)size
NM      := $(CROSS)nm

ifeq ($(PIX),unrolled)
UNROLLED := 1
else ifeq ($(PIX),looped)
UNROLLED := 0
else
$(error PIX must be "unrolled" or "looped")
endif
ifeq ($(filter $(MODE),31 23),)
$(error MODE must be 31 or 23)
endif

B := build/$(MODE)-$(PIX)

# The compiler driver keeps its temporary files out of /tmp.
export TMPDIR := $(CURDIR)/build/tmp

ASFLAGS := -fno-pic -fno-pie -march=rv32ec_zicsr -mabi=ilp32e -pipe \
           -DVID_MODE=$(MODE) -DVID_UNROLLED=$(UNROLLED) $(EXTRA)

SRC := main.S startup.S video.S kbd.S term.S snd.S demo.S rvpc.inc font.inc gfx.inc
CHARDEFS ?= ../../refs/RVPC/SOFTWARE/Demo-RVMON/src/chardefs.h

.PHONY: all all4 sizes sim sim4 font gfx clean

all: $(B)/term.bin $(B)/term.lst $(B)/term.size
	@cat $(B)/term.size

$(B)/main.o: $(SRC) Makefile
	@mkdir -p $(B) $(TMPDIR)
	$(CC) $(ASFLAGS) -c -o $@ main.S

$(B)/term.elf: $(B)/main.o link.ld
	$(LD) -m elf32lriscv -T link.ld -Map $(B)/term.map -o $@ $<

$(B)/term.bin: $(B)/term.elf
	$(OBJCOPY) -O binary $< $@

$(B)/term.lst: $(B)/term.elf
	$(OBJDUMP) -d -M numeric,no-aliases $< > $@

$(B)/term.size: $(B)/term.elf tools/sizes.sh
	sh tools/sizes.sh $(NM) $(SIZE) $< "MODE=$(MODE) PIX=$(PIX)" > $@

all4:
	@$(MAKE) --no-print-directory MODE=31 PIX=unrolled
	@$(MAKE) --no-print-directory MODE=31 PIX=looped
	@$(MAKE) --no-print-directory MODE=23 PIX=unrolled
	@$(MAKE) --no-print-directory MODE=23 PIX=looped

sizes:
	@cat build/*/term.size

# Runs the build in the project's simulator, about a minute per build.
# Writes only below $(B)/sim.  Exit status 0 = all checks passed.
EMU    ?= ../../emu/ch32emu
SIMOPT ?=
sim: $(B)/term.bin $(B)/term.size
	@PYTHONDONTWRITEBYTECODE=1 python3 -I tools/simcheck.py $(B) --emu $(EMU) --nm $(NM) $(SIMOPT)

sim4:
	@rc=0; for c in "31 unrolled" "31 looped" "23 unrolled" "23 looped"; do \
		set -- $$c; \
		$(MAKE) --no-print-directory MODE=$$1 PIX=$$2 sim || rc=1; \
	done; exit $$rc

font:
	python3 -I tools/mkfont.py $(CHARDEFS) > font.inc.new
	mv font.inc.new font.inc

gfx:
	python3 -I tools/mkgfx.py > gfx.inc.new
	mv gfx.inc.new gfx.inc

clean:
	rm -rf build
