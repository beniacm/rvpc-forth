#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
#
# ch32emu test suite: the two oracle tests (real firmware images from the
# read-only reference directory) plus the simulator's own self test.
# Run from anywhere; results and artefacts go to emu/out/.
#
#   REFS=/path/to/refs sh tests/run_tests.sh

cd "$(dirname "$0")/.." || exit 2
EMU=./ch32emu
REFS=${REFS:-../refs}
FORTH=$REFS/RV003eForth/RV003eForth.bin
RVMON=$REFS/RVPC/SOFTWARE/Demo-RVMON/RVPC-RVMON.bin
mkdir -p out
fail=0

pass() { echo "PASS  $1"; }
fail() { echo "FAIL  $1"; fail=1; }
# run NAME LOGFILE command...   (stdout of the command = UART, kept in LOGFILE.uart)
run() {
    name=$1; log=$2; shift 2
    if "$@" >"$log.uart" 2>"$log"; then pass "$name"; else
        fail "$name (see emu/$log and emu/$log.uart)"
        sed 's/^/      | /' "$log" | tail -n 12
    fi
}
has() {     # has NAME FILE PATTERN
    if grep -q -- "$3" "$2"; then pass "$1"; else fail "$1 (no '$3' in emu/$2)"; fi
}

for f in "$FORTH" "$RVMON"; do
    [ -r "$f" ] || { echo "missing reference firmware: $f"; exit 2; }
done

echo "== oracle 1: RV003eForth (USART, SysTick, flash programming, reset) =="

# One run: arithmetic, a colon definition (compiled into flash), saving the
# dictionary pointers with APP!, then a power-cycle reset that keeps flash.
run "forth: boot, arithmetic, compile to flash, power cycle, word still there" \
    out/forth1.log \
    $EMU "$FORTH" --ms 4500 \
    --uart-in '1 2 + .\r' --uart-in ': SQ DUP * ;\r' --uart-in '7 SQ .\r' \
    --uart-in "' HI APP!\r" \
    --reset-at 2500 --uart-in '@2600:7 SQ .\r' \
    --expect 'RV003eForth 2026-04-24' --expect '1 2 + . 3 ok' \
    --expect ': SQ DUP * ; ok' --expect '7 SQ . 49 ok' \
    --expect 'RV003eForth 2026-04-24' --expect '7 SQ . 49 ok'

# The same across two processes, with the flash image saved to a file.
run "forth: define SQ, save flash image" out/forth2a.log \
    $EMU "$FORTH" --ms 2500 --uart-in ': SQ DUP * ;\r' --uart-in "' HI APP!\r" \
    --save-flash out/forth.flash --expect "' HI APP! ok"
run "forth: load flash image in a new run, SQ still works" out/forth2b.log \
    $EMU --load-flash out/forth.flash --ms 2500 --uart-in '7 SQ .\r' \
    --expect '7 SQ . 49 ok'

# Flash kept readable during programming (the other stall model).
run "forth: same with --flash-nostall" out/forth3.log \
    $EMU "$FORTH" --ms 4500 --flash-nostall \
    --uart-in ': SQ DUP * ;\r' --uart-in "' HI APP!\r" \
    --reset-at 2500 --uart-in '@2600:7 SQ .\r' \
    --expect ': SQ DUP * ; ok' --expect 'RV003eForth 2026-04-24' --expect '7 SQ . 49 ok'

# Strict mode: this firmware must not trip a single fault.
run "forth: clean under --strict" out/forth4.log \
    $EMU "$FORTH" --ms 2500 --strict --uart-in ': SQ DUP * ;\r' --uart-in '7 SQ .\r' \
    --expect '7 SQ . 49 ok'

# Not an oracle, a characterisation: without APP! the eForth source restores
# LAST/CONTEXT from flash at boot, so a new word is forgotten after reset
# although its code is still in flash.
$EMU "$FORTH" --ms 4500 --quiet --uart-in ': SQ DUP * ;\r' --reset-at 2500 \
    --uart-in '@2600:7 SQ .\r' >out/forth5.log.uart 2>out/forth5.log
if grep -q 'SQ?' out/forth5.log.uart; then
    echo "INFO  forth: without \"' HI APP!\" the word is forgotten after reset (as its source implies)"
else
    echo "INFO  forth: without APP! the word survived a reset - unexpected, see emu/out/forth5.log.uart"
fi

echo "== oracle 2: RVPC-RVMON (timers, VGA, PS/2 keyboard, buzzer) =="

run "rvmon: runs 1.5 s, frame at start-up, frame after typing 1234ABCD" out/rvmon.log \
    $EMU "$RVMON" --ms 1500 --snap 380:out/rvmon_boot.png \
    --keys '@400:1234ABCD' --png out/rvmon_keys.png \
    --stats --stats-from 250 --stats-to 390 --save-ram out/rvmon.ram
has "rvmon: line period 1028 cycles, constant over the run" out/rvmon.log \
    'line period 1028\.\.1028 cycles, frame period 643528\.\.643528'
has "rvmon: 626 lines per frame" out/rvmon.log '626 lines per frame'
has "rvmon: HSync pulse 72 cycles" out/rvmon.log 'HSync pulse 72 cycles'
has "rvmon: VSync pulse 2 lines" out/rvmon.log '= 2.00 lines'
has "rvmon: all 36 PS/2 bytes delivered" out/rvmon.log 'ps2: 36 bytes'
if grep -a -q '>1234ABCD' out/rvmon.ram && grep -a -q 'RVMON 1.0 (c) Olimex' out/rvmon.ram; then
    pass "rvmon: screen memory holds the banner and '>1234ABCD'"
else
    fail "rvmon: screen memory does not hold the banner and '>1234ABCD'"
fi
if python3 tests/check_frames.py out/rvmon_boot.png out/rvmon_keys.png >out/frames.log 2>&1; then
    pass "rvmon: frame checks (geometry, straight columns, keys echoed on the prompt row)"
else
    fail "rvmon: frame checks"
fi
sed 's/^/      /' out/frames.log
echo "      measured (model, see README):"
grep -E '^video: (line period|626|HSync|VSync|lit pixels)|foreground|irq 38|irq 20' out/rvmon.log |
    sed 's/^/      /'

echo "== simulator self test (tests/selftest.S) =="

run "selftest: HPE, nesting, XW instructions, flash fast mode, USART rx irq" out/self1.log \
    $EMU tests/selftest.bin --ms 300 --uart-in 'abc' --uart-in '@100:x' --ebreak-exit \
    --expect 'HPE ok' --expect 'NEST ok' --expect 'XW ok' --expect 'FLASH ok' \
    --expect 'RX abc done'
run "selftest: illegal instruction raises exception 2" out/self2.log \
    $EMU tests/selftest.bin --ms 300 --uart-in 'abcI' --ebreak-exit --quiet --expect 'EXC 2'
for k in M U L; do
    $EMU tests/selftest.bin --ms 300 --uart-in "abc$k" --ebreak-exit --quiet \
        >out/self3.log.uart 2>out/self3.log
    lenient=$?
    $EMU tests/selftest.bin --ms 300 --uart-in "abc$k" --ebreak-exit --strict \
        >out/self4.log.uart 2>out/self4.log
    strict=$?
    if [ $lenient = 0 ] && grep -q survived out/self3.log.uart && [ $strict = 3 ] &&
        grep -q 'strict-mode fault' out/self4.log; then
        pass "selftest: fault case $k: tolerated by default, stops with status 3 under --strict"
    else
        fail "selftest: fault case $k (lenient rc=$lenient, strict rc=$strict)"
    fi
done

echo
if [ $fail = 0 ]; then echo "all tests passed"; else echo "SOME TESTS FAILED"; fi
exit $fail
