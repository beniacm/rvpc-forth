# Makefile - RVPC eForth (CH32V003, RV32EC): Forth kernel + console drivers
#
#   make                         default build: MODE=31 PIX=looped
#   make MODE=23 PIX=unrolled    one of the other combinations
#   make all4                    all four combinations, with size reports
#   make sizes                   the size report of the build (after make)
#   make test                    build, then run the tests in the simulator
#                                (../../emu/ch32emu); pass/fail, exit status
#   make test TESTOPT="--only save,marker -v"  some of them, see tools/forthtest.py
#   make test4                   the quick tests for all four combinations
#   make bench                   the benchmark alone
#   make clean
#
#   MODE = 31   31x18 characters, 56 Hz  (smallest flash with PIX=looped)
#          23   23x18 characters, 75 Hz  (less driver RAM: bigger RAM dictionary)
#   PIX  = looped     pixel code looped (smaller)
#          unrolled   Olimex's pixel code, one copy per column
#
# Output in build/<MODE>-<PIX>/:
#   forth.elf      for gdb and the simulator (one LOAD segment at address 0)
#   forth.bin      the raw image for address 0 (flash alias 0x08000000)
#   forth-16k.bin  the same, padded with 0xFF to the full 16 KB flash: use
#                  this one to program a chip that has been used before, so
#                  that no stale data is taken for saved words
#   forth.lst forth.map forth.size, and test/ (logs of "make test")
#
# Nothing here flashes a board.  The driver sources are taken from ../term
# unchanged.
#
# GPL-3.0-only, see main.S.

MODE ?= 31
PIX  ?= looped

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

TERM := ../term
B    := build/$(MODE)-$(PIX)

# The compiler driver keeps its temporary files out of /tmp.
export TMPDIR := $(CURDIR)/build/tmp

ASFLAGS := -fno-pic -fno-pie -march=rv32ec_zicsr -mabi=ilp32e -pipe -I$(TERM) -Wa,-I$(TERM) \
           -DVID_MODE=$(MODE) -DVID_UNROLLED=$(UNROLLED) $(EXTRA)

SRC := main.S forth.S $(addprefix $(TERM)/,startup.S video.S kbd.S term.S rvpc.inc font.inc)

.PHONY: all all4 sizes test test4 bench clean

all: $(B)/forth.bin $(B)/forth-16k.bin $(B)/forth-16k.elf $(B)/forth.lst $(B)/forth.size
	@cat $(B)/forth.size

$(B)/main.o: $(SRC) Makefile
	@mkdir -p $(B) $(TMPDIR)
	$(CC) $(ASFLAGS) -c -o $@ main.S

$(B)/forth.elf: $(B)/main.o link.ld
	$(LD) -m elf32lriscv -T link.ld -Map $(B)/forth.map -o $@ $<

$(B)/forth.bin: $(B)/forth.elf
	$(OBJCOPY) -O binary $< $@

$(B)/forth-16k.bin: $(B)/forth.elf
	$(OBJCOPY) -O binary --pad-to 0x4000 --gap-fill 0xff $< $@

# The padded image as an executable ELF, for programmers that load an ELF
# through gdb ("load", "compare-sections"): it rewrites the whole 16 KB.
$(B)/forth-16k.elf: $(B)/forth-16k.bin
	$(OBJCOPY) -I binary -O elf32-littleriscv -B riscv:rv32 \
	    --rename-section .data=.text,alloc,load,readonly,code,contents $< $(B)/forth-16k.o
	$(LD) -m elf32lriscv -Ttext 0 -e 0 --no-relax -o $@ $(B)/forth-16k.o
	rm -f $(B)/forth-16k.o

$(B)/forth.lst: $(B)/forth.elf
	$(OBJDUMP) -d -M numeric,no-aliases $< > $@

$(B)/forth.size: $(B)/forth.elf tools/sizes.sh
	sh tools/sizes.sh $(NM) $< "MODE=$(MODE) PIX=$(PIX)" > $@

sizes: $(B)/forth.size
	@cat $(B)/forth.size

all4:
	@$(MAKE) --no-print-directory MODE=31 PIX=looped
	@$(MAKE) --no-print-directory MODE=31 PIX=unrolled
	@$(MAKE) --no-print-directory MODE=23 PIX=looped
	@$(MAKE) --no-print-directory MODE=23 PIX=unrolled

# Runs the build in the project's simulator.  Writes only below $(B)/test.
# Exit status 0 = all checks passed.
EMU     ?= ../../emu/ch32emu
STOCK   ?= ../../refs/RV003eForth/RV003eForth.bin
TESTOPT ?=
test: all
	@PYTHONDONTWRITEBYTECODE=1 python3 -I tools/forthtest.py $(B) --emu $(EMU) --nm $(NM) \
		--stock $(STOCK) $(TESTOPT)

bench: all
	@PYTHONDONTWRITEBYTECODE=1 python3 -I tools/forthtest.py $(B) --emu $(EMU) --nm $(NM) \
		--stock $(STOCK) --only bench $(TESTOPT)

test4:
	@rc=0; for c in "31 looped" "31 unrolled" "23 looped" "23 unrolled"; do \
		set -- $$c; \
		$(MAKE) --no-print-directory MODE=$$1 PIX=$$2 test TESTOPT="--quick $(TESTOPT)" || rc=1; \
	done; exit $$rc

clean:
	rm -rf build
