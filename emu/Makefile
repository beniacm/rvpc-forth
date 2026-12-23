# SPDX-License-Identifier: GPL-3.0-or-later
# ch32emu - CH32V003 / Olimex RVPC simulator.  Needs only a C compiler.

CC      ?= cc
CFLAGS  ?= -O2 -g -Wall -Wextra -std=gnu11
LDLIBS  ?= -lm

SRC = src/cpu.c src/periph.c src/board.c src/disas.c src/main.c

all: ch32emu

ch32emu: $(SRC) src/emu.h
	$(CC) $(CFLAGS) -o $@ $(SRC) $(LDLIBS)

test: ch32emu
	sh tests/run_tests.sh

# Rebuild the self-test firmware (only needed after editing tests/selftest.S;
# the assembled tests/selftest.bin is kept in the tree).
RVPREFIX ?= riscv64-linux-gnu-
selftest-bin:
	mkdir -p out
	$(RVPREFIX)as -march=rv32ec_zicsr -mabi=ilp32e -o out/selftest.o tests/selftest.S
	$(RVPREFIX)ld -m elf32lriscv -Ttext=0 --no-relax -e _start -o out/selftest.elf out/selftest.o
	$(RVPREFIX)objcopy -O binary out/selftest.elf tests/selftest.bin

clean:
	rm -f ch32emu
	rm -rf out

.PHONY: all test clean selftest-bin
