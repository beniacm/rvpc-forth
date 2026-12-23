# SPDX-License-Identifier: GPL-3.0-or-later
#
# ch32emu self test: a tiny bare-metal program that exercises the parts of
# the simulator the two reference firmwares do not reach (hardware stacking
# with nesting, the SysTick and software interrupts, USART receive
# interrupt, fast-mode flash page erase/program, the WCH "XW" compressed
# byte/half-word instructions, faults).
#
# It checks the simulator against the author's reading of the manuals, not
# against silicon.  Build with `make selftest-bin` (needs riscv64-linux-gnu
# binutils); the resulting tests/selftest.bin is kept next to this file so
# that `make test` works without a cross toolchain.

    .equ RCC,       0x40021000
    .equ GPIOD,     0x40011400
    .equ USART1,    0x40013800
    .equ FLASHC,    0x40022000
    .equ PFIC,      0xE000E000
    .equ STK,       0xE000F000
    .equ RAMVARS,   0x20000100
    .equ PAGE,      0x00003F80      # scratch flash page (64 bytes)
    .equ HWADDR,    0x00003FC0      # scratch half-word in the next page

    # RAM variables (offsets from RAMVARS, kept in gp)
    .equ V_TICKS,   0
    .equ V_SWI,     4
    .equ V_NESTED,  8
    .equ V_RXN,     12
    .equ V_RXBUF,   16
    .equ V_BAD,     24
    .equ V_BUF,     32

    .section .text
    .globl _start
_start:
    .option push
    .option norvc
    j       reset                   # vector 0 doubles as the reset jump
    .option pop
    .word   0, 0
    .word   exc_handler             # 3: all exceptions
    .word   0, 0, 0, 0, 0, 0, 0, 0
    .word   systick_handler         # 12
    .word   0
    .word   swi_handler             # 14
    .word   0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0
    .word   usart_handler           # 32
    .word   0, 0, 0, 0, 0, 0

reset:
    li      sp, 0x20000800
    li      gp, RAMVARS
    li      a0, 3                   # hardware stacking + nesting
    csrw    0x804, a0
    li      a0, 3                   # vectored, table of absolute addresses at 0
    csrw    mtvec, a0
    li      a1, 32
    mv      a0, gp
1:  sw      zero, 0(a0)             # clear the variables
    addi    a0, a0, 4
    addi    a1, a1, -1
    bnez    a1, 1b

    # clocks, pins, USART1 at 115200 Bd from the 8 MHz reset clock
    li      a5, RCC
    li      a0, (1 << 14) | (1 << 5) | 1
    sw      a0, 0x18(a5)
    li      a5, GPIOD
    li      a0, 0x44944444          # PD5 = AF push-pull, PD6 = floating input
    sw      a0, 0(a5)
    li      a5, USART1
    li      a0, 69
    sw      a0, 8(a5)
    li      a0, (1 << 13) | (1 << 5) | (1 << 3) | (1 << 2)   # UE RXNEIE TE RE
    sw      a0, 12(a5)

    # interrupt priorities and enables
    li      a5, PFIC
    li      a0, 0xC0
    sb      a0, 0x400 + 12(a5)      # SysTick: low
    sb      a0, 0x400 + 32(a5)      # USART1: low
    sb      zero, 0x400 + 14(a5)    # software interrupt: high, pre-empts
    li      a0, (1 << 12) | (1 << 14)
    sw      a0, 0x100(a5)
    li      a0, 1
    sw      a0, 0x104(a5)           # IRQ 32
    li      a0, 0x88
    csrw    mstatus, a0

    la      a0, msg_hello
    call    puts

# ---- test 1: hardware stacking, SysTick interrupt, nested software irq ----
    li      a5, STK
    li      a0, 4000
    sw      a0, 0x10(a5)            # compare value
    sw      zero, 0x08(a5)          # counter
    li      a0, 0xF                 # enable, irq, HCLK, auto reload
    sw      a0, 0(a5)

    li      ra, 0x11110001          # every register the hardware saves
    li      t0, 0x22220005
    li      t1, 0x33330006
    li      t2, 0x44440007
    li      a0, 0x5555000A
    li      a1, 0x6666000B
    li      a2, 0x7777000C
    li      a3, 0x8888000D
    li      a4, 0x9999000E
    li      a5, 0xAAAA000F
1:  lw      s0, V_TICKS(gp)         # s0/s1 are callee saved: not touched
    li      s1, 5
    bltu    s0, s1, 1b
    li      s0, 0x11110001
    bne     ra, s0, hpe_fail
    li      s0, 0x22220005
    bne     t0, s0, hpe_fail
    li      s0, 0x33330006
    bne     t1, s0, hpe_fail
    li      s0, 0x44440007
    bne     t2, s0, hpe_fail
    li      s0, 0x5555000A
    bne     a0, s0, hpe_fail
    li      s0, 0x6666000B
    bne     a1, s0, hpe_fail
    li      s0, 0x7777000C
    bne     a2, s0, hpe_fail
    li      s0, 0x8888000D
    bne     a3, s0, hpe_fail
    li      s0, 0x9999000E
    bne     a4, s0, hpe_fail
    li      s0, 0xAAAA000F
    bne     a5, s0, hpe_fail
    li      s0, 0x20000800
    bne     sp, s0, hpe_fail
    la      a0, msg_hpe_ok
    j       2f
hpe_fail:
    la      a0, msg_hpe_bad
2:  call    puts
    li      a5, STK
    sw      zero, 0(a5)             # SysTick off

    lw      a0, V_NESTED(gp)        # every tick must have been pre-empted
    lw      a1, V_TICKS(gp)
    lw      a2, V_BAD(gp)
    bne     a0, a1, 1f
    bnez    a2, 1f
    la      a0, msg_nest_ok
    j       2f
1:  la      a0, msg_nest_bad
2:  call    puts

# ---- test 2: XW compressed byte / half-word instructions ----
    addi    a1, gp, V_BUF
    li      a0, 0x1234ABCD
    sw      a0, 0(a1)
    .2byte  0x3190                  # c.lbu  a2,1(a1)
    .2byte  0x21b6                  # c.lhu  a3,2(a1)
    li      a0, 0xAB
    bne     a2, a0, xw_fail
    li      a0, 0x1234
    bne     a3, a0, xw_fail
    li      a4, 0x5A
    .2byte  0xb1b8                  # c.sb   a4,3(a1)
    li      a4, 0xBEEF
    .2byte  0xa19a                  # c.sh   a4,0(a1)
    lw      a2, 0(a1)
    li      a0, 0x5A34BEEF
    bne     a2, a0, xw_fail
    addi    sp, sp, -16
    sw      zero, 4(sp)
    li      a0, 0x77
    .2byte  0x82c8                  # c.sbsp  a0,5(sp)
    .2byte  0x8290                  # c.lbusp a2,5(sp)
    bne     a2, a0, xw_fail_sp
    lbu     a3, 5(sp)
    bne     a3, a0, xw_fail_sp
    li      a0, 0x4321
    .2byte  0x8368                  # c.shsp  a0,6(sp)
    .2byte  0x8334                  # c.lhusp a3,6(sp)
    bne     a3, a0, xw_fail_sp
    lw      a2, 4(sp)
    li      a0, 0x43217700
    bne     a2, a0, xw_fail_sp
    addi    sp, sp, 16
    la      a0, msg_xw_ok
    j       2f
xw_fail_sp:
    addi    sp, sp, 16
xw_fail:
    la      a0, msg_xw_bad
2:  call    puts

# ---- test 3: flash: fast page erase, fast page program, half-word program ----
    li      a5, FLASHC
    li      a0, 0x45670123
    li      a1, 0xCDEF89AB
    sw      a0, 4(a5)               # KEYR
    sw      a1, 4(a5)
    sw      a0, 0x24(a5)            # MODEKEYR
    sw      a1, 0x24(a5)
    lw      a0, 0x10(a5)
    li      a1, (1 << 7) | (1 << 15)
    and     a0, a0, a1
    bnez    a0, fl_fail             # still locked?

    li      a0, 1 << 17             # page erase
    sw      a0, 0x10(a5)
    li      a1, 0x08000000 + PAGE
    sw      a1, 0x14(a5)
    li      a0, (1 << 17) | (1 << 6)
    sw      a0, 0x10(a5)
    call    fl_wait
    sw      zero, 0x10(a5)
    li      a1, PAGE
    lw      a0, 0(a1)
    addi    a0, a0, 1
    bnez    a0, fl_fail             # must read FFFFFFFF
    lw      a0, 60(a1)
    addi    a0, a0, 1
    bnez    a0, fl_fail

    li      a0, 1 << 16             # fast page program
    sw      a0, 0x10(a5)
    li      a0, (1 << 16) | (1 << 19)       # reset the page buffer
    sw      a0, 0x10(a5)
    call    fl_wait
    li      a1, 0x08000000 + PAGE
    li      a2, 0xA5000000
    li      a3, 16
1:  sw      a2, 0(a1)
    li      a0, (1 << 16) | (1 << 18)       # load the word into the buffer
    sw      a0, 0x10(a5)
    call    fl_wait
    addi    a1, a1, 4
    addi    a2, a2, 0x101
    addi    a3, a3, -1
    bnez    a3, 1b
    li      a1, 0x08000000 + PAGE
    sw      a1, 0x14(a5)
    li      a0, (1 << 16) | (1 << 6)
    sw      a0, 0x10(a5)
    call    fl_wait
    sw      zero, 0x10(a5)
    li      a1, PAGE
    li      a2, 0xA5000000
    li      a3, 16
1:  lw      a0, 0(a1)
    bne     a0, a2, fl_fail
    addi    a1, a1, 4
    addi    a2, a2, 0x101
    addi    a3, a3, -1
    bnez    a3, 1b

    li      a0, 1                   # standard programming, one half-word
    sw      a0, 0x10(a5)
    li      a1, 0x08000000 + HWADDR
    li      a0, 0x1234
    sh      a0, 0(a1)
    call    fl_wait
    li      a1, HWADDR
    lhu     a0, 0(a1)
    li      a2, 0x1234
    bne     a0, a2, fl_fail
    lhu     a0, 2(a1)
    li      a2, 0xFFFF
    bne     a0, a2, fl_fail         # the neighbour stays erased
    sw      zero, 0x10(a5)
    li      a0, (1 << 7) | (1 << 15)
    sw      a0, 0x10(a5)            # lock again
    la      a0, msg_fl_ok
    j       2f
fl_fail:
    la      a0, msg_fl_bad
2:  call    puts

# ---- test 4: USART receive interrupt ----
    la      a0, msg_rx
    call    puts
    li      a2, 3
1:  lw      a0, V_RXN(gp)
    bltu    a0, a2, 1b
    lbu     a0, V_RXBUF+0(gp)
    call    putc
    lbu     a0, V_RXBUF+1(gp)
    call    putc
    lbu     a0, V_RXBUF+2(gp)
    call    putc
    la      a0, msg_done
    call    puts

# ---- optional: provoke a fault, selected by the next received character ----
1:  lw      a0, V_RXN(gp)
    li      a2, 4
    bltu    a0, a2, 1b
    lbu     a0, V_RXBUF+3(gp)
    li      a1, 'M'
    bne     a0, a1, 2f
    li      a1, RAMVARS + 1
    lw      a0, 0(a1)               # misaligned load
    la      a0, msg_survived
    call    puts
    j       9f
2:  li      a1, 'U'
    bne     a0, a1, 3f
    li      a1, 0x50000000
    lw      a0, 0(a1)               # nothing lives here
    la      a0, msg_survived
    call    puts
    j       9f
3:  li      a1, 'L'
    bne     a0, a1, 4f
    li      a1, 0x08000000 + HWADDR
    li      a0, 0x5555
    sh      a0, 2(a1)               # flash is locked: must be ignored
    li      a1, HWADDR
    lhu     a0, 2(a1)
    li      a2, 0xFFFF
    bne     a0, a2, 9f
    la      a0, msg_survived
    call    puts
    j       9f
4:  li      a1, 'I'
    bne     a0, a1, 9f
    .4byte  0xFFFFFFFF              # illegal instruction -> exception
9:  ebreak
    j       9b

# ---------------------------------------------------------------- helpers
fl_wait:
    lw      a0, 0x0C(a5)
    andi    a0, a0, 1
    bnez    a0, fl_wait
    ret

putc:
    li      a4, USART1
1:  lw      a3, 0(a4)
    andi    a3, a3, 0x80            # TXE
    beqz    a3, 1b
    sw      a0, 4(a4)
    ret

puts:
    mv      s0, a0
    mv      s1, ra
1:  lbu     a0, 0(s0)
    beqz    a0, 2f
    call    putc
    addi    s0, s0, 1
    j       1b
2:  jr      s1

# --------------------------------------------------------------- handlers
# With hardware stacking the handlers may use ra, t0-t2 and a0-a5 freely.
systick_handler:
    li      a5, STK
    sw      zero, 4(a5)             # clear the compare flag
    lw      a0, V_TICKS(gp)
    addi    a0, a0, 1
    sw      a0, V_TICKS(gp)
    lw      a2, V_SWI(gp)
    li      t0, 0x0BADF00D          # must survive the nested interrupt
    li      a4, PFIC
    li      a3, 1 << 14
    sw      a3, 0x200(a4)           # pend the software interrupt
    nop
    nop
    nop
    nop
    lw      a3, V_SWI(gp)           # it must have run by now
    beq     a3, a2, 1f
    lw      a0, V_NESTED(gp)
    addi    a0, a0, 1
    sw      a0, V_NESTED(gp)
1:  li      a3, 0x0BADF00D
    beq     t0, a3, 2f
    sw      a3, V_BAD(gp)           # second-level stacking lost a register
2:  li      ra, 0                   # clobber everything the hardware saved
    li      t0, 0
    li      t1, 0
    li      t2, 0
    li      a0, 0
    li      a1, 0
    li      a2, 0
    li      a3, 0
    li      a4, 0
    li      a5, 0
    mret

swi_handler:
    lw      a0, V_SWI(gp)
    addi    a0, a0, 1
    sw      a0, V_SWI(gp)
    li      t0, 0
    li      a2, 0
    li      a3, 0
    li      a4, 0
    li      a5, 0
    mret

usart_handler:
    li      a5, USART1
    lw      a0, 4(a5)               # reading DATAR clears RXNE
    lw      a1, V_RXN(gp)
    li      a2, 8
    bgeu    a1, a2, 1f
    add     a2, gp, a1
    sb      a0, V_RXBUF(a2)
    addi    a1, a1, 1
    sw      a1, V_RXN(gp)
1:  mret

exc_handler:
    la      a0, msg_exc
    call    puts
    csrr    s0, mcause
    addi    a0, s0, '0'
    call    putc
    li      a0, '\n'
    call    putc
1:  ebreak
    j       1b

msg_hello:      .asciz "selftest\n"
msg_hpe_ok:     .asciz "HPE ok\n"
msg_hpe_bad:    .asciz "HPE FAIL\n"
msg_nest_ok:    .asciz "NEST ok\n"
msg_nest_bad:   .asciz "NEST FAIL\n"
msg_xw_ok:      .asciz "XW ok\n"
msg_xw_bad:     .asciz "XW FAIL\n"
msg_fl_ok:      .asciz "FLASH ok\n"
msg_fl_bad:     .asciz "FLASH FAIL\n"
msg_rx:         .asciz "RX "
msg_done:       .asciz " done\n"
msg_survived:   .asciz "survived\n"
msg_exc:        .asciz "EXC "
