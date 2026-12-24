# 
#  RV003eForth --- a RISC-V eForth for the CH32V003
#                  aka the "10 cent microcontroller"
# 
#  ----------------------------------------------------------------------------
# 
#  This work is based on MSP430eForth by Dr. Chen-Hanson Ting.
#  To be more precise, the blueprint is eForth431-msp430g2553-naken.asm.
#  That is an improved version of the original from Ting. Many thanks to
#  Michael Kalus and Manfred Mahlow for making MSP430eForth more accessible.
#  Need more info? Visit https://github.com/mikalus/eForth43-msp430g2553-naken
#
#  If you are interested in a full blown Forth for a MSP430, ARM or RISC-V MCU,
#  I highly recomment having a look at Mathias Koch's "Mecrisp" Forth systems
#  at https://mecrisp.sourceforge.net
# 
#  ----------------------------------------------------------------------------
#
#  RV003eForth
#  Copyright (C) 2026  Wolfgang Strauß  (wost)
# 
#  This program is free software: you can redistribute it and/or modify it
#  under the terms of the GNU General Public License as published by the
#  Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.
# 
#  This program is distributed in the hope that it will be useful, but
#  WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY
#  or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU General Public License
#  for more details.
# 
#  You should have received a copy of the GNU General Public License along
#  with this program.  If not, see <https://www.gnu.org/licenses/>.
#
#  ----------------------------------------------------------------------------
#
#  This file is a modified version of RV003eForth.S (RV003eForth 2026-04-24)
#  for the Olimex RVPC.  It is no longer a complete program: it is included
#  by main.S after the RVPC console drivers (../term).  The combined work is
#  distributed under the GNU General Public License, version 3.
#
#  Changes made for the RVPC, 2026-12, by the rvpc-forth authors:
#
#   - Console: KEY, ?KEY and EMIT use the PS/2 keyboard and the VGA text
#     terminal of ../term instead of USART1.  The vector table, the reset
#     code, the clock and the USART setup are gone (startup.S of the drivers
#     does that).  New words FAST SLOW PAGE AT-XY.  DUMP and WORDS are laid
#     out for a 31 (or 23) column screen; WORDS pauses when the screen is
#     full.  Backspace works across a wrapped line.  ACCEPT ends a line
#     with Enter only: when the buffer is full (64 characters now),
#     further keys are ignored (the stock word ended and executed the line
#     by itself).
#   - RAM-first dictionary: every new definition is compiled into a RAM
#     dictionary.  SAVE moves all pending definitions to flash as one block,
#     EMPTY discards them.  Tokens with bit 15 set are references into RAM
#     (NEXT, BRAN and the link fields understand them); a bit map marks the
#     cells that hold such references so that SAVE can relocate exactly
#     those.  H, , C, and the compiling words write to RAM; I! and IERASE
#     remain as raw flash primitives (they refuse to touch the kernel).
#   - Saved words are found again after reset: every SAVE block carries a
#     small header (next block, newest name, DP, turnkey vector); COLD
#     walks the chain.  The UZERO flash page and FSCAN are gone, APP! appends
#     a header-only block instead of erasing a page, FACTORY-RESET erases
#     only pages that are not blank.  An interrupted SAVE is cleaned up at
#     the next start.  MARKER makes a word that forgets itself and
#     everything saved after it.  Flash is taken back in whole pages only:
#     no page with a block that counts is ever erased, so a power failure
#     during a cleanup or while a marker forgets cannot hurt the blocks
#     before.  A "seal" gives up the rest of a page where that is needed
#     (see "The dictionary in flash").
#   - A definition that ends in an error is taken out of the dictionary
#     again (QUIT), and the rest of a colon definition is then skipped, up
#     to its ";" (or the next ":"), so that the lines of a definition that
#     did not fit are not executed as commands.  Dictionary full, data
#     space full and flash full are reported.  THEN/REPEAT/LOOP check that
#     they patch inside the dictionary.
#   - New: DO ?DO LOOP +LOOP J LEAVE UNLOOP, / MOD /MOD, MARKER, EMPTY, SAVE.
#     Removed: IALLOT IWRITE (no direct compilation to flash any more),
#     the unused [COMPILE].  ICREATE makes a table that lives in the
#     dictionary (in flash after SAVE; its data is aligned to 4 there, fill
#     it with , H, C, before the next definition).  Names and WORD are
#     limited to 31 characters, the scratch area above HERE (TOKEN, PAD) to
#     36 bytes.
#   - MS returns at once for 0.  ABORT" ends with a new line.
#   - New: SEE, a decompiler (this Forth keeps no source).  For it WHILE,
#     ELSE, REPEAT, AFT and FOR compile run time words of their own
#     (QBRANW BRANE BRANR BRANA TORF, other addresses of ?BRANCH, BRANCH
#     and >R), so words saved by an older kernel do not fit this one (they
#     never do: tokens are kernel addresses).  WORDS and SEE share the
#     paging; Esc in a listing now returns to the interpreter the way
#     an error does.
#   - Graphics characters: EMIT shows the codes 128..159: the 16 quarter
#     blocks of ../term/gfx.inc and 16 characters of the user; 160..255
#     are ignored.  127 is an arrow down (the mark of a listing that
#     waits).  TYPE, ." and the keyboard stay ASCII.
#   - New: GLYPH! ( r0 .. r7 c -- ) gives a user's character, 144..159,
#     its shape, 8 rows of 8 pixels, in flash; GLYPH@ ( c -- r0 .. r7 )
#     reads the shape of any character.  For that the table of the shapes
#     is part of this file now, near its end, and begins on a flash page:
#     the user's characters are the last two pages of it, erased in the
#     image.  I! and IERASE take these two pages too; FACTORY-RESET
#     erases them, EMPTY, SAVE and the markers leave them alone.
#   - New: BEEP ( hz ms -- ), a tone on the buzzer that plays while the
#     program goes on (../term/snd.S: an interrupt of the SysTick compare
#     register; the counter itself runs on untouched, MS reads it).
#   - MS counts each millisecond from the end of the one before, not from
#     the moment its loop noticed that end.  (With the screen on that is up
#     to a scan line later, every time: MS ran about 2 % slow.)
#   - The flash writes of SAVE and APP! stop the CPU for 3 ms each, and
#     PS/2 bits are lost meanwhile.  The keyboard driver is now made to
#     start afresh after them (VREST); before, half a key release could
#     stay behind and swallow the next key press.  Keys typed while SAVE
#     writes are lost, as they were.
#   - New words for games: SCR ( x y -- a ), the address of a screen cell;
#     CURSOR ( f -- ), the cursor shown or hidden; RND ( n -- u ), a random
#     number below n (xorshift; its cell of state is the last one of the
#     user area, and the SysTick counter is mixed into it at every call,
#     so nobody has to seed it).
#   - New: CODE name ... END-CODE, a word in machine code.  There is no
#     assembler: the opcodes are laid down with H, and , .  END-CODE adds
#     the jump to NEXT.  SAVE moves such a word as it is, so the code must
#     not depend on where it stands.
#   - New: RECURSE.
#   - New: a number with the prefix "&" (AMP_CHAR), as in &$1234, stands
#     for the word at that address: typed in, it is executed; in a
#     definition it is compiled as a token.  NUMBER? skips the prefix,
#     $INTERPRET and $COMPILE ask "&?".  Nothing checks the address.  The
#     compiler's a, got its standard name: COMPILE, ( xt -- ).
#   - Nine inner words lost their names (@EXECUTE HALIGNED 'BOOT DIGIT
#     EXTRACT DIGIT? NUMBER? TOKEN NAME>), as many others had before.  They
#     are all still there: the build lists the addresses of the words whose
#     head is a comment (tools/helpers.py, build/<...>/helpers.txt), for
#     use with the prefix "&".  All names of ANS Forth words are kept.
#   - SEE lists the words that the user has defined, not those of the
#     kernel ("kernel" is all it says of them).  A word without a name, or
#     with a name that now means another word, is shown as &$address, a
#     call of the word itself as RECURSE.  The steps through the dictionary
#     (>NAME, the size of a data word) and the choice of what to print next
#     are machine code now.  Left out: AHEAD and .ID, which nothing used.
#   - New: the call table.  Every colon word of the user is called through
#     a slot in RAM, and ": NAME ... ;" for a NAME that is such a word
#     replaces it for all its callers (" change NAME" instead of " reDef
#     NAME"); see "The call table".  Names are limited to 31 characters
#     for good: bit 5 of the length byte marks a word with a slot.
#   - New: LIST, which prints all words still in RAM (or all from a given
#     word on) the way SEE does, oldest first.  For that SEE shows tables
#     of ICREATE and words in machine code as the cells to type in again
#     (number H, ...), markers as MARKER name, variables as VARIABLE name.
#   - The cursor keys give key codes (../term/kbd.S): up 201, left 202,
#     down 203, right 204 - the letters I J K L with bit 7 set.  EMIT
#     shows nothing for them.  ACCEPT no longer makes a blank of a key
#     that is neither a printable character nor Enter nor Backspace: it
#     takes no notice of it (Tab, Esc, function and cursor keys).
#   - New: the flash says what program it holds, for a programmer that
#     reads it back.  The kernel ends with the mark "RVF1".  Behind it
#     come 16 bytes for a name, which TITLE name writes (once;
#     FACTORY-RESET erases it with the saved words), and behind the name
#     the chain of saved blocks, 16 bytes later than before.  The number
#     of blocks is the version.  See "The dictionary in flash".
#
#  The full memory map is described in main.S.
#
#  ----------------------------------------------------------------------------


###
###  RV003eForth -- Feature List
###

###  - Case insensitive. Words may be entered in upper- or lower-case.
###
###  - Cell width is 32 bit (Variables, Constants, Stack entries)
###
###  - Numbers may contain the underscore '_' as a separator for readability 
###      - Examples: $4444_4411
###
###  - Max length of word names: 63
###
###  - Direct Threaded Code (DTC)
###      - Tokens lists in compound words are 16-bit
###      - Literals are 16-bit by default (DOLIT)
###      - There is a special token for big (32-bit) literals (DOLIT32)


#  Hint:  CH32V003 has strict data alignment needs.
#         Addresses for lw and sw have to be 4-aligned or
#         there will be an exception!


# ----------------------
# Assembler settings
# ----------------------

.option norelax

# ----------------------
# Welcome message
# ----------------------

#define WELCOME_MESSAGE "RVPC eForth (RV003eForth)"


# ----------------------
# Configuration switches
# ----------------------

.equ CaseSensitive, 0   # 0: case insensitive.
                        # 1: case sensitive. All words have to be typed
                        #    exactly like they are defined in the dictionary

.equ TURNKEY_MS, 1000   # with a turnkey word installed: how long COLD
                        # watches the keyboard for Esc (= do not start it)

# ----------------------
# Memory boundaries
# ----------------------

.equ Flash_start,  0x00000000   # first Flash address for execution
.equ Flash_end,    0x00004000   # 16KB Flash (16384 bytes)
.equ Flash_offset, 0x08000000   # first Flash address for programming

.equ RAM_start,    0x20000000
.equ RAM_end,      0x20000800   #  2KB RAM   (2048 bytes)

.equ NAME_LEN,     16           # the name of the program, at CTOP (TITLE)
#define FTOP (CTOP + NAME_LEN)  // the first block of saved words

.equ GTAIL,        128          # from the end of the character shapes to
                                # CTOP: the last words of the kernel, two
                                # flash pages (link.ld checks the number)


# ----------------------
# Constants
# ----------------------

.equ one_millisec, 6000   # @48MHz -->  48000000/8/1000 = 6000


# -------------------------
# Preproccessor macros
# -------------------------

# Macros for 16-bit tokens and literals in compound words
# Needed because the assembler won't let you do
# a 16-bit or 8-bit directive (.byte or .2byte) with a 32-bit label

# Macros are designed to use with the .byte directive

# For 16-bit tokens (labels)
#define t(x) (((x)-address0)&0xff), (((x)-address0)>>8&0xff)

# For 16-bit constants (.equ)
# To use with
#    - t(DOLIT)  --> signed   (-32768 to 32767)
#    - t(DOLITU) --> unsigned (0 to 65535)
#define l(x) ((x)&0xff), ((x)>>8&0xff)

# for 32-bit constants (.equ)
# To use with t(DOLIT32)
#define ll(x) ((x)&0xff), ((x)>>8&0xff), ((x)>>16&0xff), ((x)>>24&0xff)


# ----------------------
# Register definitions
# ----------------------

#                   x0    // zero, hardwired to 0
#                   x1    // ra,   return address link register (JAL, JALR)
#                   x2    // sp,   return-stack pointer

#define addr_NEXT_  x3    // holds address of label NEXT_: for indirect jumps
#define addr_DOLST  x4    // holds address of label DOLST: for indirect jumps
#define addr_DOCON  x5    // holds address of label DOCON: for indirect jumps

#                   x6    // not_used_yet
#                   x7    // not_used_yet

#define tos         x8    // top of (data)stack
#define stack       x9    // data-stack pointer

#define ip          x10   // instruction pointer for Forth address interpreter

#define aa          x11   // working register aa
#define bb          x12   // working register bb
#define cc          x13   // working register cc
#define xx          x14   // for pointers, addresses etc.
#define yy          x15   // for pointers, addresses etc.
#define rambase     x7    // holds RAM_end: base for RAM tokens and for
                          //   the kernel's own variables (never changes)


# ----------------------
# Assembler constants
# ----------------------

.equ COMPO,   0x40  # lexicon compile only bit
.equ IMEDD,   0x80  # lexicon immediate bit
.equ SLOTT,   0x20  # lexicon bit of a colon word that has a slot in the
                    #   call table: a cell with the slot's token follows
                    #   the name (so names have 5 bits of length)
.equ NOFLAGS, 0x00  # lexicon symbol for 'no flags set'

.equ BASEE,   10    # default radix,   only used in user vars

.equ BKSPP,    8    # backspace,       used in "^H", "kTAP"
.equ LFF,     10    # line feed,       used in "CR"
.equ CRR,     13    # carriage return, used in "CR", "kTAP"


# ----------------------
# RAM layout  (the picture is in main.S)
# ----------------------
#
# Everything follows from the end of the driver RAM (DRV_RAM_END in
# rvpc.inc, which depends on the video mode) and from the sizes here.

.equ USER_SIZE,   68    # user area: 17 cells
.equ TIB_SIZE,    64    # terminal input buffer
.equ RSTACK_SIZE, 192   # return stack: 2 interrupt frames (2 x 48) + 24 cells
.equ DSTACK_SIZE, 96    # data stack: 24 cells
.equ VAR_MIN,     124   # variable space, at least (PAD_GAP of it is scratch)
.equ PAD_GAP,     36    # kept free above HERE: TOKEN buffer, number output

.equ UPP,   DRV_RAM_END                 # user area pointer,       used in "COLD"
.equ TIBB,  UPP + USER_SIZE             # terminal input buffer,   used in "TIB"
.equ RDICT, TIBB + TIB_SIZE             # RAM dictionary
.equ RPP,   RAM_end                     # return stack pointer (= rambase), "RP!"
.equ SPP,   RPP - RSTACK_SIZE           # data stack pointer,      used in "SP!", "DEPTH"
.equ VTOP,  SPP - DSTACK_SIZE           # end of the variable space

# the RAM dictionary gets what is left, in multiples of 64 bytes, together
# with its relocation map of 1 bit per 16-bit cell (1/16 of its size)
.equ RDICT_SIZE, ((VTOP - RDICT - VAR_MIN) * 16 / 17) & ~63
.equ RMAP,  RDICT + RDICT_SIZE          # relocation map; also: end of the RAM dictionary
.equ DPP,   RMAP + RDICT_SIZE / 16      # data pointer: start of the variable space
.equ VAR_SIZE, VTOP - DPP

.if (RDICT & 3) || (DPP & 3) || RDICT_SIZE < 128
   .err    # RAM layout: bad alignment or no room for the RAM dictionary
.endif


# ----------------------
# User area
# ----------------------

.equ U_BOOT,    UPP + 0     # 'BOOT    turnkey vector
.equ U_BASE,    UPP + 4     # BASE
.equ U_TEMP,    UPP + 8     # tmp
.equ U_NTIB,    UPP + 12    # #TIB
.equ U_IN,      UPP + 16    # >IN
.equ U_HLD,     UPP + 20    # HLD
.equ U_EVAL,    UPP + 24    # 'EVAL
.equ U_CONTEXT, UPP + 28    # CONTEXT  name address of the newest finished word
.equ U_CP,      UPP + 32    # CP       top of the RAM dictionary
.equ U_DP,      UPP + 36    # DP       top of the variable space
.equ U_LAST,    UPP + 40    # LAST     name address of the newest word
.equ U_CACCU,   UPP + 44    # accumulator for C,
.equ U_FCP,     UPP + 48    # flash: where the next block header goes
.equ U_FLAST,   UPP + 52    # flash: name address of the newest saved word
.equ U_FDP,     UPP + 56    # DP as of the last SAVE
.equ U_RND,     UPP + 60    # state of RND
.equ U_SLOT,    UPP + 64    # the next free slot of the call table: the end
                            #   of the room that the RAM dictionary has

.equ C_COMMA_ACCU_ADDR, U_CACCU

# offset of a RAM address from the register "rambase", for lw/sw/addi
#define RAMOFF(sym) ((sym) - RAM_end)


# -------------------------
# Bit values for masks etc.
# -------------------------
.equ BIT0,  0b00000000000000000000000000000001
.equ BIT1,  0b00000000000000000000000000000010
.equ BIT2,  0b00000000000000000000000000000100
.equ BIT3,  0b00000000000000000000000000001000
.equ BIT4,  0b00000000000000000000000000010000
.equ BIT5,  0b00000000000000000000000000100000
.equ BIT6,  0b00000000000000000000000001000000
.equ BIT7,  0b00000000000000000000000010000000
.equ BIT8,  0b00000000000000000000000100000000
.equ BIT9,  0b00000000000000000000001000000000
.equ BIT10, 0b00000000000000000000010000000000
.equ BIT11, 0b00000000000000000000100000000000
.equ BIT12, 0b00000000000000000001000000000000
.equ BIT13, 0b00000000000000000010000000000000
.equ BIT14, 0b00000000000000000100000000000000
.equ BIT15, 0b00000000000000001000000000000000
.equ BIT16, 0b00000000000000010000000000000000
.equ BIT17, 0b00000000000000100000000000000000
.equ BIT18, 0b00000000000001000000000000000000
.equ BIT19, 0b00000000000010000000000000000000
.equ BIT20, 0b00000000000100000000000000000000
.equ BIT21, 0b00000000001000000000000000000000
.equ BIT22, 0b00000000010000000000000000000000
.equ BIT23, 0b00000000100000000000000000000000
.equ BIT24, 0b00000001000000000000000000000000
.equ BIT25, 0b00000010000000000000000000000000
.equ BIT26, 0b00000100000000000000000000000000
.equ BIT27, 0b00001000000000000000000000000000
.equ BIT28, 0b00010000000000000000000000000000
.equ BIT29, 0b00100000000000000000000000000000
.equ BIT30, 0b01000000000000000000000000000000
.equ BIT31, 0b10000000000000000000000000000000



# -------------------------
# Register addresses
# -------------------------
#
# All other register addresses come from rvpc.inc of the console drivers.

# SysTick
# ------------------------------------------------
.equ STK_BASEADDR, 0xe000f000  # System counter base address

.equ STK_CTLR,     0x00        # System counter control register
.equ STK_SR,       0x04        # System counter status register
.equ STK_CNTL,     0x08        # System counter count register
.equ STK_CMPLR,    0x10        # Counting comparison register

# -------------------------
# Start of code
# -------------------------
#
# The vector table, the reset code and the clock setup are in startup.S of
# the console drivers; main.S includes them before this file.  The label
# address0 (address 0x00000000, used by the macro t(x)) is defined there.

.text


# -------------------------
# Macros
# -------------------------


# --- push/pop ---

.macro push register     # return stack
    addi sp, sp, -4
    sw   \register, 0(sp)
.endm

.macro pop register      # return stack
    lw   \register, 0(sp)
    addi sp, sp, 4
.endm


.macro pushs               # DUP   (data stack)
    addi stack, stack, -4
    sw   tos, 0(stack)
.endm

.macro pops                # DROP  (data stack)
    lw tos, 0(stack)
    addi stack, stack, 4
.endm


# --- Inner interpreter ---

.macro INEXT
    .balign 2, 0
    c.jr addr_NEXT_  # long form: jalr x0, 0(addr_NEXT_)
.endm                 # Jump to NEXT_ via address in a register 


.macro INEST
    .balign 2, 0
    c.jalr addr_DOLST  # long form: jalr ra, 0(addr_DOLST)
.endm                   # return addr is in ra.
                         # Jump to DOLST via address in a register 

.macro ICONST
    .balign 2, 0
    c.jalr addr_DOCON  # long form: jalr ra, 0(addr_DOCON)
.endm                   # return addr is in ra.
                         # Jump to DOCON via address in a register


# --- Miscellaneous ---

    #     Hex Dec   Hex Dec
    #  A  41  65    61  97  a
    #  Z  5A  90    7A  122 z

.macro lowercase reg         # Convert to lowercase.  (M. Koch)
    sltiu cc, \reg, 0x41
    bne cc, zero, 5f
        sltiu cc, \reg, 0x5B
        beq cc, zero, 5f
            addi \reg, \reg, 0x20
5:
.endm


# --- Dictionary header ---

.macro Head Flags, Name
    .balign 2, 0
    .equ Head_\@, .            # Labels for a more readable assembler listing
    .byte t(9b)                # Link Field: address of last Name Field
    .equ Name_\@, .            # Labels for a more readable assembler listing
9:  .byte \Flags | (7f - 8f)   # Name Field: flags and length of name 
8:  .ascii "\Name"             # word name
7:  .balign 2, 0
.endm


# ----------------------------
# Start inner interpreter
# ----------------------------
#
# The reset code of the drivers (startup.S) comes here with the clock at
# 48 MHz, the drivers initialised, the screen on and interrupts enabled.

main:

    # base register for RAM tokens and kernel variables
    li rambase, RAM_end

    # init return-stack pointer.  Interrupts are on: sp must be valid at
    # every instruction, so it is never loaded in two steps (lui, addi).
    mv sp, rambase

    # init data-stack pointer
    li stack, SPP
    li tos, 0

    # setup indirect jump registers for inner interpreter (code density)
    la addr_NEXT_, NEXT_
    la addr_DOLST, DOLST
    la addr_DOCON, DOCON

    # start the SysTick timer at HCLK/8 (MS depends on it)
    li  xx, STK_BASEADDR
    li  aa, 1
    sw  aa, STK_CTLR(xx)

    # start highlevel interpreting

    j COLD


# ----------------------
# eForth Dictionary
# ----------------------

    # make first dictionary entry by hand (without Header macro)
    
First_Head:
    .balign 2, 0
    
    .2byte 0       # no previous Header to link to, so linkfield is 0
9:                 # label '9' is used for header linkchain
    .byte NOFLAGS | (7f - 8f)
8:  .ascii "eForth"
7:  .balign 2, 0
    nop            # nothing to do
    INEXT


###
###  Device dependent I/O: the RVPC console drivers (../term)
###
#
#  The driver routines are called with "jal".  They preserve x3, x4, x5,
#  x8, x9 and sp, but use a0 (= ip) and a1..a5 (= aa bb cc xx yy), and
#  kbd_poll and term_emit leave t1 alone: ip waits there meanwhile.


    # ?KEY ( -- F | c T )
    # Return input character.
    Head NOFLAGS, "?KEY"
QKEY:
    pushs
    mv   t1, ip
    jal  kbd_poll           # a0 = key code or 0
    mv   aa, a0
    mv   ip, t1
    beqz aa, QKEY1
        mv tos, aa
        pushs
        li tos, -1  # true
        INEXT
QKEY1:
    li tos, 0       # false
    INEXT


    # KEY ( -- c )
    # Return input character.
    Head NOFLAGS, "KEY"
KEY:
    pushs
    mv   t1, ip
KEY1:
    jal  kbd_poll
    beqz a0, KEY1
    mv   tos, a0
    mv   ip, t1
    INEXT


    # EMIT ( c -- )
    # Send character c to the output device.
    # A backspace in the first column goes back to the end of the line
    # above (the terminal layer itself stops at the left margin), so that
    # a wrapped input line can be edited.
    Head NOFLAGS, "EMIT"
EMIT:
    mv   t1, ip
    mv   a0, tos
    li   aa, BKSPP
    bne  a0, aa, EMIT1
    lbu  aa, RAMOFF(term_col)(rambase)
    bnez aa, EMIT1
    lbu  a0, RAMOFF(term_row)(rambase)
    beqz a0, EMIT2          # top left corner: nowhere to go
    addi a0, a0, -1
    li   a1, VID_COLS-1
    jal  term_at
    j    EMIT2
EMIT1:
    jal  term_emit
EMIT2:
    mv   ip, t1
    pops
    INEXT


    # PAGE ( -- )
    # Clear the screen, cursor to the top left corner.
    Head NOFLAGS, "PAGE"
PAGE:
    jal  term_cls           # uses a2..a5 only
    INEXT


    # AT-XY ( col row -- )
    # Move the cursor.  Positions outside the screen are ignored.
    Head NOFLAGS, "AT-XY"
ATXY:
    mv   t1, ip
    mv   a0, tos            # row
    lw   a1, 0(stack)       # column
    lw   tos, 4(stack)
    addi stack, stack, 8
    jal  term_at
    mv   ip, t1
    INEXT


    # SCR ( x y -- a )
    # Address in the screen memory of column x, row y: one byte for each
    # character, a row after the other.  A program may read and write
    # there (C@ C!).  Nothing is checked: x and y must be on the screen.
    Head NOFLAGS, "SCR"
SCR:
    lw   aa, 0(stack)       # x
    addi stack, stack, 4
    sub  aa, aa, tos        # x - y
.if VID_COLS == 23
    slli bb, tos, 3
    sub  aa, aa, bb         # x - 9 y
.else
.if VID_COLS != 31
    .error "SCR: VID_COLS"
.endif
.endif
    slli tos, tos, 5
    add  tos, tos, aa       # x + 31 y  (or 23 y)
    add  tos, tos, rambase
    addi tos, tos, RAMOFF(vid_screen)
    INEXT


    # CURSOR ( f -- )
    # Hide the cursor (f = 0) or show it again.
    Head NOFLAGS, "CURSOR"
CURSOR:
    beqz tos, CURSOR1
    li   tos, VID_BLINK
CURSOR1:
    sb   tos, RAMOFF(vid_blink)(rambase)
    j    DROP


    # FAST ( -- )
    # Screen off: the monitor stays in sync on a black picture and the
    # program gets all of the CPU instead of a tenth.  Keys still work.
    Head NOFLAGS, "FAST"
FAST:
    jal  video_off          # uses a4, a5 only
    INEXT


    # SLOW ( -- )
    # Screen on again.
    Head NOFLAGS, "SLOW"
SLOW:
    jal  video_on           # uses a4, a5 only
    INEXT


    # voff ( -- f )
    # Screen off; f tells whether it was on.
    # Head NOFLAGS, "VOFF"
VOFF:
    pushs
    lui  aa, %hi(TIM2_DMAINTENR)
    lhu  tos, %lo(TIM2_DMAINTENR)(aa)
    andi tos, tos, 1        # line interrupt enabled = screen on
    j    FAST


    # vrest ( f -- )
    # Screen on again if f is not zero.  VOFF and VREST enclose the flash
    # writes of SAVE and APP!.  The CPU stands still for 3 ms at each of
    # them and loses PS/2 bits: what the keyboard sent meanwhile is in
    # pieces.  If the piece that got through is the "release" prefix of
    # the Enter key, the next key press is taken for a release and
    # swallowed.  So the keyboard driver is made to start afresh: with
    # kbd_tail a whole ring behind, kbd_poll sees an overrun, empties the
    # ring and forgets prefixes and modifiers.
    # Head NOFLAGS, "VREST"
VREST:
    lbu  aa, RAMOFF(kbd_tail)(rambase)
    addi aa, aa, 2*KBD_RING
    sb   aa, RAMOFF(kbd_tail)(rambase)
    mv   aa, tos
    pops
    bnez aa, SLOW
    INEXT


###
###  The kernel
###


    # doLIT   ( -- w )
    # Push an inline literal as 16-bit signed 
    # Head COMPO, "doLIT"
DOLIT:
    pushs
    lh   tos, 0(ip)      # signed, 16 bit
    addi ip, ip, 2
    INEXT

    # doLITU   ( -- w )
    # Push an inline literal as 16-bit unsigned 
    # Head COMPO, "doLITU"
DOLITU:
    pushs
    lhu  tos, 0(ip)      # unsigned, 16 bit
    addi ip, ip, 2
    INEXT

    # doLIT32   ( -- w )
    # Push an inline literal as 32-bit from unaligned address
    # Head COMPO, "doLIT32"
DOLIT32:
    pushs
    lhu  tos, 2(ip)     # load upper 16 bits
    slli tos, tos, 16   # shift left 16 positions
    lhu  aa, 0(ip)      # load lower 16 bits
    or   tos, tos, aa
    addi ip, ip, 4
    INEXT


    # doCON ( -- a )
    # Run time routine for CONSTANT, VARIABLE and CREATE.
    # Head COMPO, "doCON"
DOCON:
    pushs
    lhu  tos, 2(ra)     # load upper 16 bits
    slli tos, tos, 16   # shift left 16 positions
    lhu  aa, 0(ra)      # load lower 16 bits
    or   tos, tos, aa
   INEXT


    # doLIST ( -- )
    # Process colon list..
    # Head NOFLAGS, "doLIST"
DOLST:
    addi   sp, sp, -4     # PUSH ip to return stack
    sw     ip, 0(sp)      #  "
    mv     ip, ra         # return addr is now in ip
# NEXT_ (copy)
    lh     aa, 0(ip)
    c.addi ip, 2
    bltz   aa, RAMTOK
    c.jr   aa


    # EXIT ( -- )
    # Terminate a colon definition.
    Head NOFLAGS, "EXIT"
EXIT:
    lw     ip, 0(sp)       # POP IP from return stack
    addi   sp, sp, 4       #  "
NEXT_:
    # Tokens are 16 bit.  0x0000..0x7FFF is an address in flash; a token
    # with bit 15 set is an address in RAM, stored as (address - RAM_end).
    # The halfword is loaded sign-extended, so that one branch tells the
    # two apart and one addition restores the RAM address.
    # A RAM token that is odd is a call through the call table: it is
    # (address of a slot - RAM_end + 1), and the slot, 16 bits in RAM,
    # holds where the word is now, as a token of one of the two other
    # kinds.  Every colon word that the user defines is called this way
    # (see "The call table"); the words of the kernel are not.
    lh     aa, 0(ip)       # Load halfword signed
    c.addi ip, 2           # Increment ip by token size. 16 bit token = 2 bytes
    bltz   aa, RAMTOK      # a word in the RAM dictionary, or a slot
    c.jr   aa              # Jump to address in aa
RAMTOK:
    c.add  aa, rambase
    andi   bb, aa, 1
    beqz   bb, RAMTOK1
    lh     aa, -1(aa)      # the slot
    bltz   aa, RAMTOK2
RAMTOK1:
    c.jr   aa
RAMTOK2:
    c.add  aa, rambase
    c.jr   aa


    # EXECUTE ( ca -- )
    # Execute the word at ca
    Head NOFLAGS, "EXECUTE"
EXECU:
    mv aa, tos
    pops
    jr aa


    # @EXECUTE ( a -- )
    # Execute vector stored in unaligned address a
    # Head NOFLAGS, "@EXECUTE"
ATEXE:
    lhu  aa, 2(tos)   # load upper 16 bits
    slli aa, aa, 16   # shift left 16 positions
    lhu  bb, 0(tos)   # load lower 16 bits
    or   aa, aa, bb
    pops
    jr  aa


    # branch ( -- )
    # Branch to an inline address (flash, or RAM as in NEXT_).
    # BRANA, BRANE and BRANR are BRANCH as AFT, ELSE and REPEAT compile it,
    # QBRANW is ?BRANCH as WHILE compiles it and TORF is >R as FOR compiles
    # it: the same code under another address, so that SEE can tell what
    # the source was.
    # Head COMPO, "BRANCH"
BRANA:
    nop
BRANE:
    nop
BRANR:
    nop
BRAN:
    lh   ip, 0(ip)
    bltz ip, BRAN1
    INEXT
BRAN1:
    c.add ip, rambase
    INEXT


    # ?branch ( f -- )
    # Branch if flag is zero.
    # Head COMPO, "?BRANCH"
QBRANW:
    nop
QBRAN:    
    mv   aa, tos
    pops
    beqz aa, BRAN
    j    SKIP


    # &? ( -- )
    # Behind NUMBER? in $INTERPRET and $COMPILE: branch if the number was
    # written with the prefix AMP_CHAR ("&$1234": the word at that address,
    # not the number).  The text is still where TOKEN put it, at HERE.
.equ AMP_CHAR, '&'
AMPQ:
    lw   aa, RAMOFF(U_DP)(rambase)
    lbu  aa, 1(aa)
    addi aa, aa, -AMP_CHAR
    beqz aa, BRAN
    j    SKIP


    # next    ( -- )
    # Run time code for the single index loop.
    #    : next ( -- ) \ hilevel model
    #      r> r> dup if 1 - >r @ >r exit then drop cell+ >r ;
    # Head COMPO, "(NEXT)"
DONXT:
    lw    aa, 0(sp)
    addi  aa, aa, -1        # decrement index
    sw    aa, 0(sp)
    bge   aa, zero, BRAN    # loop back
    addi  sp, sp, 4         # discard index
SKIP:
    addi  ip, ip, 2         # exit loop
    INEXT
 

    # ! ( w a-addr -- )
    # Write 32-bit value to aligned memory address
    Head NOFLAGS, "!"
STORE:
    lw   aa, 0(stack)
    sw   aa, 0(tos)      # 32-bit access
    lw   tos, 4(stack)
    addi stack, stack, 8
    INEXT


    # @ ( a-addr -- w )
    # Get 32-bit value from aligned memory address
    Head NOFLAGS, "@"
AT:
    lw   tos, 0(tos)    # 32-bit access
    INEXT


    Head NOFLAGS, "H!"
HSTORE:
    lw   aa,  0(stack)
    sh   aa,  0(tos)
    lw   tos, 4(stack)
    addi stack, stack, 8
    INEXT


    Head NOFLAGS, "H@"
HAT:
    lhu tos, 0(tos)
    INEXT


    Head NOFLAGS, "H@SIGNED"
HATS:
    lh tos, 0(tos)
    INEXT


    # a@ ( b -- a )
    # Fetch the address that a 16-bit cell refers to: a link field, for
    # example.  Bit 15 set means an address in RAM (see NEXT_ and A,).
    # Head NOFLAGS, "A@"
AAT:
    lh   tos, 0(tos)
    bgez tos, AAT1
    add  tos, tos, rambase
AAT1:
    INEXT


    # C! ( c b -- )
    # Pop the data stack to byte memory.
    Head NOFLAGS, "C!"
CSTOR:
    lw   aa, 0(stack)
    sb   aa, 0(tos)
    lw   tos,   4(stack)
    addi stack, stack, 8
    INEXT


    # C@ ( b -- c )
    # Push byte memory location to the data stack.
    Head NOFLAGS, "C@"
CAT:
    lbu  tos, 0(tos)
    INEXT


    Head NOFLAGS, "C@SIGNED"
CATS:
    lb tos, 0(tos)
    INEXT


    # RP! ( -- )
    # init return stack pointer.
    # Head NOFLAGS, "RP!"
RPSTO:
    mv   sp, rambase    # RPP, in ONE instruction: an interrupt may come
    INEXT               # between any two, and it pushes 48 bytes at sp


    # R>  ( -- w )
    # Pop the return stack to the data stack.
    Head NOFLAGS, "R>"
RFROM:
    pushs
    pop  tos
    INEXT


    # R@ ( -- w )
    # Copy top of return stack to the data stack.
    Head NOFLAGS, "R@"
RAT:   
    pushs
    lw   tos, 0(sp)
    INEXT


    # I ( -- w )
    # An alias for R@
    Head NOFLAGS, "I"
    j RAT

 
    # >R ( w -- )
    # Push the data stack to the return stack.
    Head COMPO, ">R"
TOR:
    push tos
    pops
    INEXT
TORF:
    j    TOR


    # SP! ( -- )
    # Init data stack pointer.
    # Head NOFLAGS, "SP!"
SPSTO:   
    li   stack, SPP
    li   tos, 0
    INEXT


    # DROP ( w -- )
    # Discard top stack item.
    Head NOFLAGS, "DROP"
DROP:
    pops
    INEXT


    # DUP ( w -- w w )
    # Duplicate the top stack item.
    Head NOFLAGS, "DUP"
DUP:
    pushs
    INEXT


    # SWAP ( w1 w2 -- w2 w1 )
    # Exchange top two stack items.
    Head NOFLAGS, "SWAP"
SWAP:
    mv    aa, tos
    lw    tos, 0(stack)
    sw    aa, 0(stack)
    INEXT


    # OVER ( w1 w2 -- w1 w2 w1 )
    # Copy second stack item to top.
    Head NOFLAGS, "OVER"
OVER:
    addi  stack, stack, -4
    sw    tos, 0(stack)
    lw    tos, 4(stack)
    INEXT


    # 0< ( n -- t )
    # Return true if n is negative.
    Head NOFLAGS, "0<"
ZLESS:
    srai  tos, tos, 31
    INEXT


    # AND ( w w -- w )
    # Bitwise AND.
    Head NOFLAGS, "AND"
ANDD:
    lw   aa, 0(stack)
    addi stack, stack, 4
    and  tos, tos, aa
    INEXT


    # OR ( w w -- w )
    # Bitwise inclusive OR.
    Head NOFLAGS, "OR"
ORR:
    lw   aa, 0(stack)
    addi stack, stack, 4
    or   tos, tos, aa
    INEXT


    # XOR ( w w -- w )
    # Bitwise exclusive OR.
    Head NOFLAGS, "XOR"
XORR:
    lw   aa, 0(stack)
    addi stack, stack, 4
    xor  tos, tos, aa
    INEXT


###
###  Common functions
###


    # ?DUP ( w -- w w | 0 )
    # Dup tos if its is not zero.
    Head NOFLAGS, "?DUP"
QDUP:
    bne tos, zero, DUP
    INEXT


    # ROT ( w1 w2 w3 -- w2 w3 w1 )
    # Rot 3rd item to top.
    Head NOFLAGS, "ROT"
ROT:
    lw aa,  0(stack)
    sw tos, 0(stack)
    lw tos, 4(stack)
    sw aa,  4(stack)
    INEXT


    # 2DROP ( w w -- )
    # Discard two items on stack.
    Head NOFLAGS, "2DROP"
DDROP:
    lw tos, 4(stack)         # M. Koch
    addi stack, stack, 8
    INEXT


    # 2DUP ( w1 w2 -- w1 w2 w1 w2 )
    # Duplicate top two items.
    Head NOFLAGS, "2DUP"
DDUP:
    lw   aa, 0(stack)       # M. Koch
    addi stack, stack, -8
    sw   tos, 4(stack)
    sw   aa, 0(stack)
    INEXT


    # + ( w w -- sum )
    # Add top two items.
    Head NOFLAGS, "+"
PLUS:
    lw   aa, 0(stack)
    addi stack, stack, 4
    add  tos, tos, aa
    INEXT


    # D+ ( d d -- d )
    # Double addition.
    Head NOFLAGS, "D+"
DPLUS:
    lw   aa, 8(stack)    # M.Koch
    lw   bb, 0(stack)
    add  cc, aa, bb
    sw   cc, 8(stack)
    sltu cc, cc, aa
    lw   aa, 4(stack)
    add  tos, aa, tos
    add  tos, tos, cc
    addi stack, stack, 8
    INEXT


    # NOT ( w -- w )
    # One's complement of tos.
    Head NOFLAGS, "NOT"
INVER:
    xori tos, tos, -1
    INEXT


    # NEGATE  ( n -- -n )
    # Two's complement of tos.
    Head NOFLAGS, "NEGATE"
NEGAT:
    sub  tos, zero, tos
    INEXT


    # DNEGATE ( d -- -d )
    # Two's complement of top double.
    Head NOFLAGS, "DNEGATE"
DNEGA:
    lw   aa,  0(stack)   # Low    # M. Koch
    xori aa,  aa, -1
    xori tos, tos, -1
    addi bb,  aa, 1
    sw   bb,  0(stack)
    sltu aa,  bb, aa
    add  tos, tos, aa
    INEXT


    # - ( n1 n2 -- n1-n2 )
    # Subtraction.
    Head NOFLAGS, "-"
SUBB:
    lw   aa, 0(stack)
    addi stack, stack, 4
    sub  tos, aa, tos
    INEXT


    # ABS ( n -- n )
    # Return the absolute value of n.
    Head NOFLAGS, "ABS"
ABSS:
    srai aa, tos, 31   # extend MSB to -1 or 0   (M. Koch)
    add  tos, tos, aa
    xor  tos, tos, aa
    INEXT


    # = ( w w -- t )
    # Return true if top two are equal.
    Head NOFLAGS, "="
EQUAL:    
    lw    aa, 0(stack)
    addi  stack, stack, 4
    xor   tos, tos, aa     # (M. Koch)
    sltiu tos, tos, 1
    sub   tos, zero, tos
    INEXT

 
    # U< ( u u -- t )
    # Unsigned compare of top two items.
    Head NOFLAGS, "U<"
ULESS:
    lw   aa, 0(stack)
    addi stack, stack, 4
    sltu tos, aa, tos      # (M. Koch)
    sub  tos, zero, tos
    INEXT


    # < ( n1 n2 -- t )
    # Signed compare of top two items.
    Head NOFLAGS, "<"
LESS:
    lw   aa, 0(stack)
    addi stack, stack, 4
    slt  tos, aa, tos      # (M. Koch)
    sub  tos, zero, tos
    INEXT


    # > ( n1 n2 -- t )
    # Signed compare of top two items.
    Head NOFLAGS, ">"
GREAT:
    lw   aa, 0(stack)
    addi stack, stack, 4
    slt  tos, tos, aa     # (M. Koch)
    sub  tos, zero, tos
    INEXT


    # MAX ( n n -- n )
    # Return the greater of two top stack items.
    Head NOFLAGS, "MAX"
MAX:
    lw   aa, 0(stack)
    addi stack, stack, 4
    blt  aa, tos, MAX1   # (M. Koch)
        mv tos, aa
MAX1:
    INEXT


    # MIN ( n n -- n )
    # Return the smaller of top two stack items.
    Head NOFLAGS, "MIN"
MIN:
    lw   aa, 0(stack)
    addi stack, stack, 4   # (M. Koch)
    blt  tos, aa, MIN1
        mv tos, aa
MIN1:
    INEXT


###
###  Divide
###

    # U/MOD  ( u1 u2 -- urem uquot )
    # Unsigned divide of a single by a single. Return mod and quotient.
    #
    # In this Forth core only used by EXTRACT (EXTRC)
    #
   Head NOFLAGS, "U/MOD"
UMOD:

    # Not in original MSP430eForth.
    # Code is borrowed from Quintus  (M. Koch)

    push x10

    # used registers
    # x10
    # x14
    # x15
    # x8   tos
    # x9   stack

    # popda x10   # Quintus macro
    mv x10, tos
    pops

    # Catch divide by zero ...
    bne x10, zero, UMOD1
        li x15, -1         # Ergebnis -1, um mit dem RISC-V-Verhalten
                           #    konsistent zu sein. Für ARM: Ergebnis Null.
        j u_divmod_finished  # Alles ist Rest
UMOD1:
    li x14, 1    # Zähler
    li x15, 0    # Ergebnis

    # Shift left the denominator until it is greater than the numerator
    bgeu x10, x8, UMOD3
    blt x10, zero, UMOD3    # Don't shift if denominator would overflow
UMOD2:
      slli x14, x14, 1
      slli x10, x10, 1
      blt x10, zero, UMOD3
      bltu x10, x8, UMOD2
UMOD3:
    bltu x8, x10, UMOD4    # if (num>denom)
        sub x8, x8, x10      # numerator -= denom
        or x15, x15, x14     # result(x15) |= bitmask(x14)
UMOD4:
    srli x10, x10, 1    # denom(x10) >>= 1
    srli x14, x14, 1    # bitmask(x14) >>= 1
    bne x14, zero, UMOD3

u_divmod_finished:
    # pushda x15   # Quintus macro
    pushs
    mv x8, x15

    pop x10

   INEXT


###
###  Multiply
###


    # UM* ( u u -- ud )
    # Unsigned multiply. Return double product.
    #
    # In this Forth core only used by * (STAR) and M* (MSTAR)
    #
    Head NOFLAGS, "UM*"
UMSTA:

    # Code is borrowed from Quintus  (M.Koch)

    push x10   # ip (instruction pointer)

    # x10        # Result high
    # x11        # Result low
    # x12        # 1. Factor
    #  x8 tos    # 2. Factor
    # x14        # 
    # x15        # Counter
    #  x9  stack

    lw x12, 0(x9)

    # Multiply x12 * x8, Result in x10:x11
    li x10, 0    # Clear result-high
    li x11, 0    # Clear result-low
    li x15, 32   # Set loop counter
UMSTA1:
    srli x14, x11, 31    # last Result * 2
    add  x11, x11, x11
    add  x10, x10, x10
    or   x10, x10, x14

    srai x14, x8, 31
    slli x8,  x8, 1
    beq  x14, zero, UMSTA2

       # x10:x11 + 0:x12
       add  x11, x11, x12
       sltu x14, x11, x12
       add  x10, x10, x14
UMSTA2:
    addi x15, x15, -1
    bne  x15, zero, UMSTA1

    sw x11, 0(x9)   # result low
    mv x8,  x10     # result high

    pop x10   # ip (instruction pointer) 

    INEXT


    # * ( n n -- n )
    # Signed multiply. Return single product.
    #
    # In this Forth core only used by NUMBER? (NUMBQ)
    #
    Head NOFLAGS, "*"
STAR:
    INEST
    .byte t(UMSTA), t(DROP)
    .byte t(EXIT)


###
###  Miscellaneous
###


    # 1+ ( a -- a+1 )
    # Increment
    Head NOFLAGS, "1+"
ONEP:    
    addi tos, tos, 1
    INEXT


    # 1- ( a -- a-1 )
    # Decrement
    Head NOFLAGS, "1-"
ONEM:   
    addi tos, tos, -1
    INEXT


    # 2+ ( a -- a+2 )
    # Add 2 to address
    # Head NOFLAGS, "2+"
TWOP:    
    addi tos, tos, 2
    INEXT


    # 2- ( a -- a-2 )
    # Subtract 2 from address
    # Head NOFLAGS, "2-"
TWOM:    
    addi  tos, tos, -2
    INEXT


    # 2* ( n -- 2*n )
    # Multiply tos by 2
    Head NOFLAGS, "2*"
TWOSTAR:    
    add  tos, tos, tos
    INEXT


    # 2/ ( n -- n/2 )
    # Divide tos by 2 (signed)
    Head NOFLAGS, "2/"
TWOSLASH:    
    srai  tos, tos, 1
    INEXT


# ----- LSHIFT, RSHIFT, ARSHIFT  wost++2025-10-18 -----

    # lshift ( x n -- x' )   shift x left by n bits.
    Head NOFLAGS, "LSHIFT"
LSHIFT:
    lw aa, 0(stack)
    addi stack, stack, 4
    sll tos, aa, tos
    INEXT


    # rshift ( x n -- x' )   shift x right by n bits.
    Head NOFLAGS, "RSHIFT"
RSHIFT:
    lw aa, 0(stack)
    addi stack, stack, 4
    srl tos, aa, tos
    INEXT


    # arshift ( x n -- x' )   shift x right by n bits, propagating MSB.
    Head NOFLAGS, "ARSHIFT"
ARSHIFT:
    lw aa, 0(stack)
    addi stack, stack, 4
    sra tos, aa, tos
    INEXT

# -----------------------------------------------------


    # ALIGNED ( c-addr -- a-addr )
    # Align address to the cell boundary.
    Head NOFLAGS, "ALIGNED"
ALIGNED:
    addi tos, tos, 0b0011       #  4-aligned
    andi tos, tos, 0xfffffffc
    INEXT


    # haligned ( c-addr -- ha-addr )
    # Align address to the half-cell (16-bit) boundary.
    # Head NOFLAGS, "HALIGNED"
HALIGNED:
    addi tos, tos, 0b0001       #  2-aligned
    andi tos, tos, 0xfffffffe
    INEXT


    # >CHAR ( c -- c )
    # Filter non-printing characters.
    # Head NOFLAGS, ">CHAR"
TCHAR:
    INEST
    .byte t(BLANK), t(MAX)           # mask msb
    .byte t(DOLIT), l(126), t(MIN)   # check for printable
    .byte t(EXIT)


    # DEPTH ( -- n )
    # Return the depth of the data stack.
    Head NOFLAGS, "DEPTH"
DEPTH:
    li   aa, SPP          # starting value
    sub  aa, aa, stack    # subtract actual value
    pushs
    srai tos, aa, 2       # /4 (cell size)  =  no. of elements on data stack
    INEXT


    # PICK ( ... +n -- ... w )
    # Copy the nth stack item to tos.
    Head NOFLAGS, "PICK"
PICK:
    sll tos, tos, 2        # *4 (cell size)
    add tos, tos, stack
    lw tos, 0(tos)
    INEXT


###
###  Memory access
###


    # +! ( n a -- )
    # Add n to the contents at address a.
    Head NOFLAGS, "+!"
PSTOR:
    lw aa,  0(stack)    # value to add
    lw bb,  0(tos) 
    add aa, aa, bb
    sw aa,  0(tos) 
    lw tos, 4(stack)
    addi stack, stack, 8
    INEXT


    # COUNT ( b -- b+1 +n )
    # Return count byte of a string and add 1 to byte address.
    Head NOFLAGS, "COUNT"
COUNT:
    addi tos, tos, 1   #  M. Koch
    pushs
    lbu tos, -1(tos)
    INEXT


    # CMOVE ( b1 b2 u -- )
    # Copy u bytes from b1 to b2.
    Head NOFLAGS, "CMOVE"
CMOVE:
    lw   aa, 0(stack)   # destination
    lw   bb, 4(stack)   # source
    addi stack, stack, 8
    j    CMOVE2
CMOVE1:
    lbu  cc, 0(bb)
    sb   cc, 0(aa)
    addi bb, bb, 1
    addi aa, aa, 1
CMOVE2:
    addi tos, tos, -1
    blt  tos, zero, CMOVE3    # TODO: can be improved with "bgt tos,zero,CMOVE1"
    j CMOVE1
CMOVE3:
    j DROP


    # FILL ( b u c -- )
    # Fill u bytes of character c to area beginning at b.
    Head NOFLAGS, "FILL"
FILL:
    lw   aa, 0(stack)   # count
    lw   bb, 4(stack)   # destination
    addi stack, stack, 8
    j    FIL2
FIL1:
    sb tos, 0(bb)
    addi bb, bb, 1
FIL2:
    addi aa, aa, -1
    blt aa, zero, FIL3
    j FIL1
FIL3:
    j DROP



###
###  User variables
###


    # 'BOOT ( -- a )   \ The application startup vector
    # Head NOFLAGS, "'BOOT"
TBOOT:
    ICONST
    .4byte U_BOOT


    # BASE ( -- a )   \ Storage of the radix base for numeric I/O
    Head NOFLAGS, "BASE"
BASE:
    ICONST
    .4byte U_BASE


    # tmp ( -- a )   \ A temporary storage location used in parse and find
    # Head COMPO, "tmp"
TEMP:
    ICONST
    .4byte U_TEMP


    # #TIB ( -- a )   \ Hold the character pointer while parsing input stream
    Head NOFLAGS, "#TIB"
NTIB:
    ICONST
    .4byte U_NTIB


    # >IN ( -- a )   \ Hold the character pointer while parsing input stream
    Head NOFLAGS, ">IN"
INN:
    ICONST
    .4byte U_IN


    # HLD ( -- a )   \ Hold a pointer in building a numeric output string
    # Head NOFLAGS, "HLD"
HLD:
    ICONST
    .4byte U_HLD


    # 'EVAL ( -- a )   \ A area to specify vocabulary search order
    # Head NOFLAGS, "'EVAL"
TEVAL:
    ICONST
    .4byte U_EVAL


    # CONTEXT ( -- a )   \ A area to specify vocabulary search order
    # Head NOFLAGS, "CONTEXT"
CNTXT:
    ICONST
    .4byte U_CONTEXT


    # CP ( -- a )   \ Point to the top of the RAM dictionary
    Head NOFLAGS, "CP",
CP:
    ICONST
    .4byte U_CP


    # DP ( -- a )   \ Point to the bottom of the free ram area
    Head NOFLAGS, "DP"
DP:
    ICONST
    .4byte U_DP


    # LAST ( -- a )   \ Point to the last name in the name dictionary
    # HEAD NOFLAGS, "LAST"
LAST:
    ICONST
    .4byte U_LAST


    # fcp ( -- a )   \ Flash: where the header of the next block will be
    # Head NOFLAGS, "FCP"
FCP:
    ICONST
    .4byte U_FCP


    # flast ( -- a )   \ Flash: name address of the newest saved word
    # Head NOFLAGS, "FLAST"
FLAST:
    ICONST
    .4byte U_FLAST


    # fdp ( -- a )   \ DP as of the last SAVE
    # Head NOFLAGS, "FDP"
FDP:
    ICONST
    .4byte U_FDP


    # rdict ( -- a )   \ Start of the RAM dictionary
    # Head NOFLAGS, "RDICT"
RDICT0:
    ICONST
    .4byte RDICT


    # HERE ( -- a )   \ Return the top of the data space in RAM
    Head NOFLAGS, "HERE"
HERE:
    INEST
    .byte t(DP), t(AT), t(EXIT)


    # PAD ( -- a )   \ Return the address of a temporary buffer
    # Number output grows down from here to HERE; TOKEN and WORD put their
    # string at HERE.
    Head NOFLAGS, "PAD"
PAD:
    INEST
    .byte t(HERE), t(DOLIT), l(PAD_GAP), t(PLUS), t(EXIT)


    # TIB ( -- a )   \ Return the address of the terminal input buffer
    Head NOFLAGS, "TIB"
TIB:
    ICONST
    .4byte TIBB

###
###  Numeric output, single precision
###


    # DIGIT ( u -- c )
    # Convert digit u to a character.
    # Head NOFLAGS, "DIGIT"
DIGIT:
    li aa, 10
    bltu tos, aa, DIGIT1
    addi tos, tos, 7
DIGIT1:
    addi tos, tos, '0'
    INEXT


    # EXTRACT ( n base -- n c )
    # Extract the least significant digit from n.
    # Head NOFLAGS, "EXTRACT"
EXTRC:
    INEST
    .byte t(UMOD)
    .byte t(SWAP), t(DIGIT)
    .byte t(EXIT)


    # <# ( -- )
    # Initiate the numeric output process.
    Head NOFLAGS, "<#"
BDIGS:
    INEST
    .byte t(PAD), t(HLD), t(STORE)
    .byte t(EXIT)


    # HOLD ( c -- )
    # Insert a character into the numeric output string.
    Head NOFLAGS, "HOLD"
HOLD:
    INEST
    .byte t(HLD), t(AT), t(ONEM)
    .byte t(DUP), t(HLD), t(STORE), t(CSTOR)
    .byte t(EXIT)


    # # ( u -- u )
    # Extract one digit from u and append the digit to output string.
    Head NOFLAGS, "#"
DIG:
    INEST
    .byte t(BASE), t(AT), t(EXTRC), t(HOLD)
    .byte t(EXIT)


    # #S ( u -- 0 )
    # Convert u until all digits are added to the output string.
    Head NOFLAGS, "#S"
DIGS:
    INEST
DIGS1:
    .byte t(DIG), t(DUP), t(QBRAN), t(DIGS2)
    .byte t(BRAN), t(DIGS1)
DIGS2:
    .byte t(EXIT)


    # SIGN ( n -- )
    # Add a minus sign to the numeric output string.
    Head NOFLAGS, "SIGN"
SIGN:
    INEST
    .byte t(ZLESS), t(QBRAN), t(SIGN1)
    .byte t(DOLIT), l('-'), t(HOLD)
SIGN1:
    .byte t(EXIT)


    # #> ( w -- b u )
    # Prepare the output string to be TYPE'd.
    Head NOFLAGS, "#>"
EDIGS:
    INEST
    .byte t(DROP), t(HLD), t(AT)
    .byte t(PAD), t(OVER), t(SUBB)
    .byte t(EXIT)


    # str ( n -- b u )
    # Convert a signed integer to a numeric string.
    # Head NOFLAGS, "STR"
STR:
    INEST
    .byte t(DUP), t(TOR), t(ABSS)
    .byte t(BDIGS), t(DIGS), t(RFROM)
    .byte t(SIGN), t(EDIGS)
    .byte t(EXIT)


    # HEX ( -- )
    # Use radix 16 as base for numeric conversions.
    Head NOFLAGS, "HEX"
HEX:
    li aa, 16
RADIX1:
    sw aa, RAMOFF(U_BASE)(rambase)
    INEXT


    # DECIMAL ( -- )
    # Use radix 10 as base for numeric conversions.
    Head NOFLAGS, "DECIMAL"
DECIM:
    li aa, 10
    j  RADIX1


    # binary ( -- )    wost++2025-10-23
    # Use radix 2 as base for numeric conversions.
    Head NOFLAGS, "BINARY"
BINARY:
    li aa, 2
    j  RADIX1


###
###  Numeric input, single precision
###


    # DIGIT? ( c base -- u t )
    # Convert a character to its numeric value. A flag indicates success.
    # Head NOFLAGS, "DIGIT?"
DIGTQ:
    lw aa, 0(stack)

.if CaseSensitive
    # nothing to do in this case
.else
    lowercase aa   # A-Z --> a-z  (doesn't affect other ascii's)
.endif

    addi aa, aa, -'0'  # subtract 48 (ASCII '0')
    bltu aa, zero, DIGTQ_FALSE
    li bb, 10
    bltu aa, bb, DIGTQ1

.if CaseSensitive
    addi aa, aa, -7   # gap between '9' and 'A'
.else
    addi aa, aa, -39  # gap between '9' and 'a'
.endif

    bltu aa, bb, DIGTQ_FALSE
DIGTQ1:
    sw aa, 0(stack)
    bltu aa, tos, DIGTQ_TRUE
DIGTQ_FALSE:
    li tos, 0
    INEXT
DIGTQ_TRUE:
    li tos, -1
    INEXT


    #
    #    Extended Version of NUMBER?
    #
    #    - leading radix identifiers: $(hex), %(binary), #(decimal)
    #    - character literals: 'c' (character surrounded by single quotes)
    #    - underscore '_' allowed between digits for increased readability
    #
    # NUMBER? ( a -- n T | a F )
    # Convert a number string to integer. Push a flag on tos.
    # Head NOFLAGS, "NUMBER?"
NUMBQ:
    INEST
    .byte t(BASE), t(AT), t(TOR), t(DOLIT), l(0), t(OVER), t(COUNT)
    # a "&" in front of the number is skipped here: see "&?"
    .byte t(OVER),t(CAT),t(DOLIT),l(AMP_CHAR),t(EQUAL),t(QBRAN),t(NUMQ00)
    .byte t(SWAP), t(ONEP), t(SWAP), t(ONEM)
NUMQ00:
    .byte t(OVER),t(CAT),t(DOLIT),l('$'),t(EQUAL),t(QBRAN),t(NUMQ0A)
    .byte t(HEX),t(BRAN),t(NUMQ0Z)
NUMQ0A:
    .byte t(OVER),t(CAT),t(DOLIT),l('%'),t(EQUAL),t(QBRAN),t(NUMQ0B)
    .byte t(DOLIT),l(2),t(BASE),t(STORE),t(BRAN),t(NUMQ0Z)
NUMQ0B:
    .byte t(OVER),t(CAT),t(DOLIT),l('#'),t(EQUAL),t(QBRAN),t(NUMQ0C)
    .byte t(DECIM),t(BRAN),t(NUMQ0Z)
NUMQ0C:
    .byte t(DUP),t(DOLIT),l(3),t(EQUAL),t(QBRAN),t(NUMQ1)
    .byte t(OVER),t(CAT),t(DOLIT),l('\''),t(EQUAL),t(QBRAN),t(NUMQ1)
    .byte t(OVER)
    .byte t(TWOP),t(CAT),t(DOLIT),l('\''),t(EQUAL),t(QBRAN),t(NUMQ1)
    .byte t(RFROM),t(DDROP),t(DDROP)
    .byte t(TWOP),t(CAT),t(DOLIT),l(-1)
    .byte t(EXIT)
NUMQ0Z:
     .byte t(SWAP), t(ONEP), t(SWAP), t(ONEM)
NUMQ1:
    .byte t(OVER), t(CAT), t(DOLIT), l('-'), t(EQUAL), t(TOR)
    .byte t(SWAP), t(RAT), t(SUBB), t(SWAP), t(RAT), t(PLUS), t(QDUP)
    .byte t(QBRAN), t(NUMQ6)
    .byte t(ONEM), t(TOR)
NUMQ2:
    .byte t(DUP), t(TOR), t(CAT), t(BASE), t(AT), t(DIGTQ)
    .byte t(QBRAN), t(NUMQ4)
    .byte t(SWAP), t(BASE), t(AT), t(STAR), t(PLUS), t(RFROM), t(ONEP)
NUMQ2_:
    # IF loop-counter < 2  goto NUMQ2A
    .byte t(DOLIT),l(1),t(RAT),t(LESS),t(QBRAN),t(NUMQ2A)
    # IF char<>"_"  goto NUMQ2A
    .byte t(DUP),t(CAT),t(DOLIT),l('_'),t(EQUAL),t(QBRAN),t(NUMQ2A)
    .byte t(ONEP)                   # address++
    .byte t(RFROM),t(ONEM),t(TOR)   # loop-counter--
    .byte t(BRAN),t(NUMQ2_)
NUMQ2A:
    .byte t(DONXT), t(NUMQ2)
    .byte t(RAT), t(SWAP), t(DROP), t(QBRAN), t(NUMQ3)
    .byte t(NEGAT)
NUMQ3:
    .byte t(SWAP)
    .byte t(BRAN), t(NUMQ5)
NUMQ4:
    .byte t(RFROM), t(RFROM), t(DDROP), t(DDROP), t(DOLIT), l(0)
NUMQ5:
    .byte t(DUP)
NUMQ6:
    .byte t(RFROM), t(DDROP), t(RFROM), t(BASE), t(STORE)
    .byte t(EXIT)


###
###  Terminal output
###


    # BL ( -- ' ' )
    # Return 32, the blank character.
    Head NOFLAGS, "BL"
BLANK:
    ICONST
    .4byte ' '


    # SPACE ( -- )
    # Send the blank character to the output device.
    Head NOFLAGS, "SPACE"
SPACE:
    INEST
    .byte t(BLANK), t(EMIT)
    .byte t(EXIT)


    # SPACES ( +n -- )
    # Send n spaces to the output device.
    Head NOFLAGS, "SPACES"
SPACS:
    INEST
   .byte t(DOLIT), l(0), t(MAX), t(TOR), t(BRAN), t(CHAR2)
CHAR1:
   .byte t(SPACE)
CHAR2:
   .byte t(DONXT), t(CHAR1)
   .byte t(EXIT)


    # TYPE ( b u -- )
    # Output u characters from b.
    Head NOFLAGS, "TYPE"
TYPEE:
    INEST
    .byte t(TOR), t(BRAN), t(TYPE2)
TYPE1:
    .byte t(DUP), t(CAT), t(TCHAR), t(EMIT)
    .byte t(ONEP)
TYPE2:
    .byte t(DONXT), t(TYPE1)
    .byte t(DROP)
    .byte t(EXIT)


    # CR ( -- )
    # Output a carriage return and a line feed.
    Head NOFLAGS, "CR"
CR:
    INEST
    .byte t(DOLIT), l(CRR), t(EMIT)
    .byte t(DOLIT), l(LFF), t(EMIT)
    .byte t(EXIT)


    # do$ ( -- a )
    # Return the address of a compiled string.
    # Head COMPO, "DO$"
DOSTR:
    INEST
    .byte t(RFROM), t(RAT), t(RFROM), t(COUNT), t(PLUS)
    .byte t(HALIGNED), t(TOR), t(SWAP), t(TOR)
    .byte t(EXIT)


    # $"| ( -- a )
    # Run time routine compiled by $". Return address of a compiled string.
    # Head COMPO, "$\"|"
STRQP:
    INEST
    .byte t(DOSTR), t(EXIT)  # force a call to do$


    # ."| ( -- )
    # Run time routine of ." . Output a compiled string.
    # Head COMPO, ".\"|"
DOTQP:
    INEST
    .byte t(DOSTR), t(COUNT), t(TYPEE)
    .byte t(EXIT)


    # .R ( n +n -- )
    #  Display an integer in a field of n columns, right justified.
    Head NOFLAGS, ".R"
DOTR:
    INEST
    .byte t(TOR), t(STR), t(RFROM), t(OVER), t(SUBB)
    .byte t(SPACS), t(TYPEE)
    .byte t(EXIT)


    # U.R ( u +n -- )
    # Display an unsigned integer in n column, right justified.
    Head NOFLAGS, "U.R"
UDOTR:
    INEST
    .byte t(TOR), t(BDIGS), t(DIGS), t(EDIGS)
    .byte t(RFROM), t(OVER), t(SUBB), t(SPACS), t(TYPEE)
    .byte t(EXIT)


    # U. ( u -- )
    # Display an unsigned integer in free format.
    Head NOFLAGS, "U."
UDOT:
    INEST
    .byte t(BDIGS), t(DIGS), t(EDIGS), t(SPACE), t(TYPEE)
    .byte t(EXIT)


    # .   ( w -- )
    # Display an integer in free format, preceeded by a space.
    Head NOFLAGS, "."
DOT:
    INEST
    .byte t(NSTR), t(SPACE), t(TYPEE)   # signed if decimal, else unsigned
    .byte t(EXIT)


    # ? ( a-addr -- )
    # Display the contents in a memory cell.
    Head NOFLAGS, "?"
QUEST:
    INEST
    .byte t(AT), t(DOT)
    .byte t(EXIT)


###
###  Parsing
###


    # (parse) ( b u c -- b u delta ; <string> )
    # Scan string delimited by c. Return found string and its offset.
    # Head NOFLAGS, "(PARSE)"
PARS:
    INEST
    .byte t(TEMP), t(STORE), t(OVER), t(TOR), t(DUP), t(QBRAN), t(PARS8)
    .byte t(ONEM), t(TEMP), t(AT), t(BLANK), t(EQUAL), t(QBRAN), t(PARS3)
    .byte t(TOR)
PARS1:
    .byte t(BLANK), t(OVER), t(CAT)   # skip leading blanks ONLY
    .byte t(SUBB), t(ZLESS), t(INVER), t(QBRAN), t(PARS2)
    .byte t(ONEP), t(DONXT), t(PARS1)
    .byte t(RFROM), t(DROP), t(DOLIT), l(0), t(DUP), t(EXIT)
PARS2:
    .byte t(RFROM)
PARS3:
    .byte t(OVER), t(SWAP), t(TOR)
PARS4:
    .byte t(TEMP), t(AT), t(OVER), t(CAT), t(SUBB)   # scan for delimiter
    .byte t(TEMP), t(AT), t(BLANK), t(EQUAL), t(QBRAN), t(PARS5)
    .byte t(ZLESS)
PARS5:
    .byte t(QBRAN), t(PARS6)
    .byte t(ONEP), t(DONXT), t(PARS4)
    .byte t(DUP), t(TOR), t(BRAN), t(PARS7)
PARS6:
    .byte t(RFROM), t(DROP), t(DUP), t(ONEP), t(TOR)
PARS7:
    .byte t(OVER), t(SUBB), t(RFROM), t(RFROM), t(SUBB), t(EXIT)
PARS8:
    .byte t(OVER), t(RFROM), t(SUBB)
    .byte t(EXIT)


    # PARSE ( c -- b u ; <string> )
    # Scan input stream and return counted string delimited by c.
    # Head NOFLAGS, "PARSE"
PARSE:
    INEST
    .byte t(TOR), t(TIB), t(INN), t(AT), t(PLUS)  # current input buf pointer
    .byte t(NTIB), t(AT), t(INN), t(AT), t(SUBB)  # remaining count
    .byte t(RFROM), t(PARS), t(INN), t(PSTOR)
    .byte t(EXIT)


    # .(  ( -- )
    # Output following string up to next ) .
    Head IMEDD, ".("
DOTPR:
    INEST
    .byte t(DOLIT), l(')'), t(PARSE), t(TYPEE)
    .byte t(EXIT)


    # (  ( -- )
    # Ignore following string up to next ) . A comment.
    Head IMEDD, "("
PAREN:
    INEST
    .byte t(DOLIT), l(')'), t(PARSE), t(DDROP)
    .byte t(EXIT)


    # \ ( -- )
    # Ignore following text till the end of line.
    Head IMEDD, "\\"
BKSLA:
    INEST
    .byte t(NTIB), t(AT), t(INN), t(STORE)
    .byte t(EXIT)


    # CHAR ( -- c )
    # Parse next word and return its first character.
    Head NOFLAGS, "CHAR"
CHAR:
    INEST
    .byte t(BLANK), t(PARSE), t(DROP), t(CAT)
    .byte t(EXIT)


    # TOKEN ( -- a ; <string> )
    # Parse a word from input stream and copy it to HERE, as a counted
    # string of at most 31 characters, followed by a zero byte.
    # Head NOFLAGS, "TOKEN"
TOKEN:
    INEST
    .byte t(BLANK),t(PARSE)
TOKEN1:
    .byte t(PACKN), t(EXIT)

    # packn ( b u -- a )
    # Copy a string to HERE as a counted string (see TOKEN).
PACKN:
    INEST
    .byte t(DOLIT),l(31),t(MIN)    # PAD_GAP bytes are free above HERE
    .byte t(HERE), t(DDUP), t(CSTOR), t(ONEP)
    .byte t(SWAP), t(CMOVE), t(HERE)
    .byte t(DOLIT), l(0), t(HERE), t(COUNT), t(PLUS), t(CSTOR)
    .byte t(EXIT)


    # WORD ( c -- a ; <string> )
    # Parse a word from input stream and copy it to HERE (see TOKEN).
    Head NOFLAGS, "WORD"
WORDD:
    INEST
    .byte t(PARSE), t(BRAN), t(TOKEN1)


###
###  Dictionary search
###


    # NAME> ( na -- ca )
    # Return a code address given a name address.
    # Head NOFLAGS, "NAME>"
NAMET:
    mv   xx, tos
    jal  dict_cfa      # (skips the name and, if there is one, the slot cell)
    mv   tos, aa
    INEXT


    # SAME? ( a a -- a a f|0 )
    # Compare u cells in two strings. Return 0 if identical.
    # Head NOFLAGS, "SAME?"
SAMEQ:
    pushs
    lw tos, 4(stack)
    lbu tos, 0(tos)
SAME1:
    lw aa, 4(stack)
    add aa, aa, tos
    lbu aa, 0(aa)
.if CaseSensitive
    # nothing to do here
.else
    lowercase aa
.endif
    lw bb, 0(stack)
    add bb, bb, tos
    lbu bb, 0(bb)
.if CaseSensitive
    # nothing to do here
.else
    lowercase bb
.endif
    # sub aa, aa, bb        #  wost--2025-10-18
    # bne aa, zero, SAME2   #  wost--2025-10-18
    bne aa, bb, SAME2       #  wost++2025-10-18
    addi tos, tos, -1
    bne tos, zero, SAME1 
    INEXT
SAME2:
    li tos, -1  # true
    INEXT


    # NAME? ( a -- ca na | a F )
    # Search all context vocabularies for a string.
    # Head NOFLAGS, "NAME?"
NAMEQ:
    INEST
    .byte t(CNTXT), t(AT)
FIND1:
    .byte t(DUP), t(QBRAN), t(FIND3)     # end of dictionary
    .byte t(OVER), t(CAT)
    .byte t(OVER), t(CAT)
    .byte t(DOLIT), l(0x1f), t(ANDD)     # max chars in a name: 31
    .byte t(EQUAL), t(QBRAN), t(FIND4)
    .byte t(SAMEQ)
    .byte t(QBRAN), t(FIND2)             # match
FIND4:
    .byte t(TWOM), t(AAT), t(BRAN), t(FIND1)
FIND2:
    .byte t(SWAP), t(DROP), t(DUP), t(NAMET), t(SWAP), t(EXIT)
FIND3:
    .byte t(EXIT)

    #  : NAME? ( a -- ca na | a F )
    #     CONTEXT @
    #     BEGIN 
    #        ( a link ) DUP 0= IF ( a 0 ) EXIT THEN
    #        ( a link )                 OVER C@
    #        ( a link len_a )           OVER C@ 
    #        ( a link len_a len_link )  $1F <> IF
    #           ( FIND4: )  CELL- H@
    #        ELSE
    #           SAME? 0= IF
    #              ( FIND2: )  SWAP DROP DUP NAME> SWAP EXIT
    #           THEN
    #        THEN
    #     AGAIN  ;


###
###   Terminal input
###


    # ^H ( bot eot cur -- bot eot cur )
    # Backup the cursor by one character.
    # Head NOFLAGS, "^H"
BKSP:
    INEST
    .byte t(TOR), t(OVER), t(RFROM), t(SWAP), t(OVER), t(XORR)
    .byte t(QBRAN), t(BACK1)
    .byte t(DOLIT), l(BKSPP), t(EMIT), t(ONEM)
    .byte t(BLANK), t(EMIT), t(DOLIT), l(BKSPP), t(EMIT)
BACK1:
    .byte t(EXIT)

    #  : ^H ( bot eot cur -- bot eot cur|cur-1 )
    #     >R OVER R>   ( bot eot bot cur )
    #     SWAP OVER    ( bot eot cur bot cur )
    #     <> IF        ( bot eot cur )
    #        8 EMIT  1-  32 EMIT  8 EMIT
    #     THEN  ;


    # TAP ( bot eot cur c -- bot eot cur )
    # Accept and echo the key stroke and bump the cursor.
    # Head NOFLAGS, "TAP"
TAP:
    INEST
    .byte t(DUP), t(EMIT), t(OVER), t(CSTOR), t(ONEP)
    .byte t(EXIT)

    #  : TAP ( bot eot cur c -- bot eot cur+1 )
    #     DUP EMIT OVER ( bot eot cur c cur )
    #     C! 1+  ;


    # ACCEPT ( b u -- b u )
    # Accept characters to input buffer. Return with actual count.
    # RVPC: the line ends with Enter only.  When the buffer is full, further
    # characters are not taken (the stock word ended the line by itself
    # then, and executed it).  Other control characters and the key codes
    # from 0x7F on (function and cursor keys) are not taken either (the
    # stock word made blanks of them).  kTAP is part of this word now.
    Head NOFLAGS, "ACCEPT"
ACCEP:
    INEST
    .byte t(OVER), t(PLUS), t(OVER)
ACCP1:
    .byte t(KEY)
    .byte t(DUP), t(DOLIT), l(CRR), t(XORR), t(QBRAN), t(ACCP4)
    .byte t(DUP), t(DOLIT), l(BKSPP), t(XORR), t(QBRAN), t(ACCP2)
    .byte t(DUP), t(BLANK), t(SUBB), t(DOLIT), l(95), t(ULESS)
    .byte t(QBRAN), t(ACCP3)
    .byte t(TOR), t(DDUP), t(XORR), t(RFROM), t(SWAP), t(QBRAN), t(ACCP3)
    .byte t(TAP), t(BRAN), t(ACCP1)
ACCP2:
    .byte t(DROP), t(BKSP), t(BRAN), t(ACCP1)
ACCP3:
    .byte t(DROP), t(BRAN), t(ACCP1)
ACCP4:
    .byte t(DROP), t(SWAP), t(DROP), t(OVER), t(SUBB)
    .byte t(EXIT)

    #  : ACCEPT ( b u -- b u )
    #     OVER + OVER  ( bot eot cur )
    #     BEGIN  KEY  DUP 13 <> WHILE
    #        DUP 8 = IF  DROP ^H
    #        ELSE
    #           DUP 32 - 95 U< IF                  # printable ASCII
    #              >R 2DUP XOR R> SWAP IF  TAP  ELSE  DROP  THEN
    #           ELSE  DROP  THEN
    #        THEN
    #     REPEAT
    #     DROP SWAP DROP OVER -  ;


    # QUERY ( -- )
    # Accept input stream to terminal input buffer.
    Head NOFLAGS, "QUERY"
QUERY:
    INEST
    .byte t(TIB), t(DOLIT), l(TIB_SIZE), t(ACCEP), t(NTIB), t(STORE)
    .byte t(DROP), t(DOLIT), l(0), t(INN), t(STORE)
    .byte t(EXIT)


###
###  Error handling
###


    # QUIT inits return stack. ERROR inits both stacks.

    # ERROR ( a -- )
    # Return address of a null string with zero count.
    # Head NOFLAGS, "ERROR"
ERROR:
    INEST
    .byte t(SPACE), t(COUNT), t(TYPEE)
    .byte t(DOLIT), l('?'), t(EMIT), t(CR), t(SPSTO)
    .byte t(QUIT)


    # ABORT"  ( f -- )
    # Run time routine of ABORT" . Abort with a message.
    # Head COMPO, "ABORT\""
ABORQ:
    INEST
    .byte t(QBRAN), t(ABOR1)   # text flag
    .byte t(DOSTR), t(COUNT), t(TYPEE), t(CR), t(SPSTO), t(QUIT)   # pass error string
ABOR1:
    .byte t(DOSTR), t(DROP)
    .byte t(EXIT)


###
###  Text interpreter
###


    # $INTERPRET ( a -- )
    # Interpret a word. If failed, try to convert it to an integer.
    # Head NOFLAGS, "$INTERPRET"
INTER:
    INEST
    .byte t(NAMEQ)   # ( ca na | a F )
    .byte t(QDUP)    # ?defined
    .byte t(QBRAN), t(INTE1)
    .byte t(CAT)
    .byte t(DOLIT), l(COMPO), t(ANDD)  # ?compile only lexicon bits
    .byte t(ABORQ)
    .byte 13
    .ascii " compile only"
INTE0:
    .byte t(EXECU), t(EXIT)   # execute defined word
INTE1:
    .byte t(NUMBQ)    # convert a number
    .byte t(QBRAN), t(INTE2)
    .byte t(AMPQ), t(INTE0)   # &number: run the word at that address
    .byte t(EXIT)
INTE2:
    .byte t(ERROR)    # error


    # [ ( -- )
    # Start the text interpreter.
    Head IMEDD, "["
LBRAC:
    INEST
    .byte t(DOLIT), t(INTER), t(TEVAL), t(STORE)
    .byte t(EXIT)


    # .OK ( -- )
    # Display 'ok' only while interpreting.
    # Head NOFLAGS, ".OK"
DOTOK:
    INEST
    .byte t(DOLIT), t(INTER), t(TEVAL), t(AT), t(EQUAL)
    .byte t(QBRAN), t(DOTO1)
    .byte t(DOTQP)
    .byte 3
    .ascii " ok"
DOTO1:
    .byte t(CR)
    .byte t(EXIT)


    # ?STACK  ( -- )
    # Abort if the data stack underflows.
    # Head NOFLAGS, "?STACK"
QSTAC:
    INEST
    .byte t(DEPTH), t(ZLESS)  # check only for underflow
    .byte t(ABORQ)
    .byte 10
    .ascii " underflow"
    .byte 0
    .byte t(EXIT)


    # EVAL    ( -- )
    # Interpret the input stream.
    # Head NOFLAGS, "EVAL"
EVAL:
    INEST
EVAL1:
    .byte t(TOKEN), t(DUP), t(CAT)       # ?input stream empty
    .byte t(QBRAN), t(EVAL2)
    .byte t(TEVAL), t(ATEXE), t(QSTAC)   # evaluate input, check stack
    .byte t(BRAN), t(EVAL1)
EVAL2:
    .byte t(DROP), t(DOTOK)   # prompt
    .byte t(EXIT)


    # abandon ( -- )
    # Back to interpreting; and take an unfinished definition out of the
    # RAM dictionary again: LAST is ahead of CONTEXT from the moment a
    # header is built until OVERT links the finished word.  If the error
    # came while compiling (":" sets that state before anything else), the
    # rest of the definition's text must not be taken for commands (the
    # lines of a definition that did not fit would be executed, with
    # whatever is on the stack): it is skipped, up to its ";".  Then QUIT
    # goes on with the line at hand instead of asking for a new one.
    # Head NOFLAGS, "ABANDON"
ABANDON:
    INEST
    .byte t(TEVAL), t(AT), t(LBRAC)
    .byte t(LAST), t(AT), t(CNTXT), t(AT), t(XORR), t(QBRAN), t(ABAN1)
    .byte t(LAST), t(AT), t(TWOM), t(CPSTO)     # back to its link field
    .byte t(CNTXT), t(AT), t(LAST), t(STORE)
ABAN1:
    .byte t(DOLIT), t(SCOMP), t(XORR), t(QBRAN), t(ABAN2)
    .byte t(EXIT)
ABAN2:
    .byte t(DOLIT), t(SKIPW), t(TEVAL), t(STORE)
    .byte t(RFROM), t(TWOP), t(TOR), t(EXIT)    # (past the QUERY of QUIT)


    # skip ( a -- )
    # What 'EVAL does with a word while the rest of a broken colon
    # definition is skipped: nothing, until the word is ";" (back to
    # interpreting) or ":" (the same, and that definition starts).
SKIPW:
    INEST
    .byte t(COUNT), t(ONEM), t(QBRAN), t(SKIPW2)
SKIPW1:
    .byte t(DROP), t(EXIT)
SKIPW2:
    .byte t(CAT), t(DOLIT), l(':'), t(SUBB)
    .byte t(DUP), t(QBRAN), t(SKIPW3)
    .byte t(ONEM), t(QBRAN), t(LBRAC+2)         # ";"
    .byte t(EXIT)
SKIPW3:
    .byte t(DROP), t(LBRAC), t(BRAN), t(COLON+2)


    # QUIT ( -- )
    # Reset return stack pointer and start text interpreter.
    Head NOFLAGS, "QUIT"
QUIT:
    INEST
    .byte t(RPSTO)
    .byte t(ABANDON)           # an error inside a definition ends here
QUIT1:
    .byte t(QUERY)             # get input
    .byte t(EVAL)
    .byte t(BRAN), t(QUIT1)    # continue till error

###
###  Flash primitives
###
#
#  Two subroutines (called with "jal", return in ra) do all the flash
#  work.  They refuse addresses outside the user part of the flash
#  (CTOP .. Flash_end) and the two pages of the user's characters (UGLYPH,
#  see GLYPH!), so the kernel cannot be damaged from Forth.
#  Both wait for the flash controller, about 3 ms.


    # in:  yy = address (even), aa = value;  the cell must be erased
    # out: aa = value, 16 bit       clobbers: bb cc yy t1
flash_prog16:
    slli aa, aa, 16
    srli aa, aa, 16
    andi bb, yy, 1
    bnez bb, flash_ret          # reason: halfwords can only be written at even addr.
    jal  t1, flash_user         # reason: destination is in the kernel or
                                #         outside of Flash
    lhu  bb, 0(yy)
    li   cc, 0xffff
    bne  bb, cc, flash_ret      # reason: destination is not erased
    beq  aa, cc, flash_ret      # reason: no need to write a value that is
                                #         already at the destination
    jal  t1, flash_unlock
    li   cc, 1                  # PG (standard ProGramming)
    sw   cc, FLASH_CTLR(bb)
    li   cc, Flash_offset       # Flash is programmed at 0x08000000
    add  yy, yy, cc
    sh   aa, 0(yy)              # store halfword in Flash
flash_finish:
    lw   cc, FLASH_STATR(bb)    # wait until bit0 (BUSY) is cleared (ca. 3ms)
    andi cc, cc, 1
    bnez cc, flash_finish
    lw   cc, FLASH_STATR(bb)    # clear bit5 (EOP): a "write a 1 to clear" bit
    sw   cc, FLASH_STATR(bb)
    li   cc, 0x8080             # PG and FTER off, set FLOCK and LOCK again
    sw   cc, FLASH_CTLR(bb)
flash_ret:
    ret

    # in:  yy = address of a 64-byte page      clobbers: bb cc yy t1
flash_erase64:
    andi bb, yy, 63
    bnez bb, flash_ret          # reason: a page always starts at a multiple of 64
    jal  t1, flash_user         # reason: page is in the kernel or outside of Flash
    jal  t1, flash_unlock
    li   cc, FLASH_KEY1         # Unlock Fast Programming Mode
    sw   cc, FLASH_MODEKEYR(bb)
    li   cc, FLASH_KEY2
    sw   cc, FLASH_MODEKEYR(bb)
    li   cc, 0x20000            # bit17: FTER (Fast ERase, 64 byte page erase)
    sw   cc, FLASH_CTLR(bb)
    li   t1, Flash_offset
    add  yy, yy, t1
    sw   yy, FLASH_ADDR(bb)     # first address of page
    addi cc, cc, 0x40           # bit6: STRT
    sw   cc, FLASH_CTLR(bb)
    j    flash_finish

    # May the flash at yy be written?  Returns (through t1) if it is in
    # the user part, CTOP .. Flash_end, or in the two pages of the user's
    # characters, which lie GTAIL bytes below CTOP.  If not, it ends the
    # routine that asked (ret).                     clobbers: bb
flash_user:
    la   bb, CTOP
    bltu yy, bb, flash_user2
    li   bb, Flash_end
    bgeu yy, bb, flash_ret
flash_user1:
    jr   t1
flash_user2:
#if TERM_GFX
    sub  bb, bb, yy             # so far below CTOP: 1 ..
    addi bb, bb, -(GTAIL + 1)
    sltiu bb, bb, 8 * TERM_USR_N
    bnez bb, flash_user1
#endif
    ret

    # out: bb = FLASH_BASE, flash unlocked     clobbers: cc; returns through t1
flash_unlock:
    li   bb, FLASH_BASE
    li   cc, FLASH_KEY1
    sw   cc, FLASH_KEYR(bb)
    li   cc, FLASH_KEY2
    sw   cc, FLASH_KEYR(bb)
    jr   t1


    # I! ( n a -- )
    # Write a halfword (16 bit) into an erased cell of the user Flash.
    # SAVE is the normal way to get words into flash; this is the raw tool.
    Head NOFLAGS, "I!"
ISTORE:
    mv   yy, tos   # address
    lw   aa, 0(stack)   # value to be written
    lw   tos, 4(stack)
    addi stack, stack, 8
    jal  flash_prog16
    INEXT


    # IERASE ( a -- )
    # Erase one page (64 bytes) in user Flash (16KB)
    # a has to be the first address in that page.
    Head NOFLAGS, "IERASE"
IERASE:
    mv   yy, tos
    pops
    jal  flash_erase64
    INEXT


    # blank? ( a n -- f )
    # True if the n bytes from a (both even) are erased flash: all 0xFFFF.
    # Head NOFLAGS, "BLANK?"
PBLANK:
    lw   xx, 0(stack)
    addi stack, stack, 4
    add  yy, xx, tos
    li   tos, -1
    li   cc, 0xffff
PBLANK1:
    bgeu xx, yy, PBLANK2
    lhu  aa, 0(xx)
    addi xx, xx, 2
    beq  aa, cc, PBLANK1
    li   tos, 0
PBLANK2:
    INEXT


    # iwrite ( src dest n -- )
    # Copy n bytes (n even) from src to dest.  Dest is in flash memory.
    # Head NOFLAGS, "IWRITE"
IWRITE:
    INEST
    .byte t(TWOSLASH), t(TOR), t(BRAN), t(IWRITE2)
IWRITE1:
    .byte t(OVER), t(HAT), t(OVER), t(ISTORE)
    .byte t(TWOP), t(SWAP), t(TWOP), t(SWAP)
IWRITE2:
    .byte t(DONXT), t(IWRITE1)
    .byte t(DDROP)
    .byte t(EXIT)


###
###  The user's characters: GLYPH! GLYPH@
###
#
#  The shapes of all characters are one table in flash, 8 bytes for each
#  code from 32 on, which the line interrupt of the drivers reads: the
#  ASCII font, an arrow down as 127, the 16 quarter blocks 128..143, and
#  16 characters of the user, 144..159.  The table is near the end of this
#  file ("The character shapes").  The user's part, UGLYPH, is two flash
#  pages with nothing else in them, erased in the image: GLYPH! writes a
#  character there.
#
#  A byte of the table is a row of 8 pixels, the leftmost in bit 0.  The
#  two words have the leftmost pixel in bit 7, so that a row typed in
#  binary reads like the picture; rev8 turns the bits round.
#
#  GLYPH! works on a copy of the character's page in RAM.  It needs no
#  buffer of its own for that: the screen is off while it works (as for
#  SAVE), and then nobody uses the line buffers of the video driver.  The
#  first 64 bytes of them hold the copy.

#if TERM_GFX
#define UGLYPH (font_end - 8 * TERM_USR_N)

    # in:  aa = a row of 8 pixels (more bits are ignored)
    # out: bb = the 8 bits in reverse order, and bit 8 set
    # clobbers: aa cc
rev8:
    li   bb, 1
rev8a:
    slli bb, bb, 1
    andi cc, aa, 1
    or   bb, bb, cc
    srli aa, aa, 1
    srli cc, bb, 8              # the 1 from the start, after 8 turns
    beqz cc, rev8a
    ret

    # in:  tos = a character code, bb = minus the number of codes that
    #      are allowed; the last one of them is always 159
    # out: tos = the address of its 8 bytes in the table.  For another
    #      code it does not return: error.          clobbers: bb
glyph_addr:
    addi tos, tos, -(0x80 + TERM_GFX_N + TERM_USR_N)
    bltu tos, bb, glyph_err
    slli tos, tos, 3
    la   bb, font_end
    add  tos, tos, bb
    ret
glyph_err:
    jal  ip, NEXT_              # go on as a colon list, never to return
    .byte t(TRUE), t(ABORQ)
    .byte 7
    .ascii " glyph?"
    .balign 2, 0


    # GLYPH@ ( c -- r0 r1 r2 r3 r4 r5 r6 r7 )
    # The shape of character c, 32..159: its 8 rows, the top one first.
    # In a row bit 7 (128) is the leftmost pixel.
    Head NOFLAGS, "GLYPH@"
GLYPHAT:
    li   bb, -(96 + TERM_GFX_N + TERM_USR_N)
    jal  glyph_addr
    mv   xx, tos
    j    GLYPHAT2
GLYPHAT1:
    pushs
GLYPHAT2:
    lbu  aa, 0(xx)
    addi xx, xx, 1
    jal  rev8
    andi tos, bb, 0xff
    andi aa, xx, 7
    bnez aa, GLYPHAT1
    INEXT


    # GLYPH! ( r0 r1 r2 r3 r4 r5 r6 r7 c -- )
    # Give character c, 144..159, a shape: 8 rows, the top one first.  In
    # a row bit 7 (128) is the leftmost pixel; bits above bit 7 are
    # ignored.  The shape is written to flash at once, and stays until
    # the character gets another one or FACTORY-RESET erases it.
    # A place that is still erased is programmed as it is.  For a
    # character that has a shape already the page of 64 bytes is erased
    # and written again, with the other 7 characters in it as they were
    # (a power failure at that moment can cost these 8 characters, no
    # more).  The same shape again writes nothing.
    # (With fewer than 8 rows on the stack the character gets a shape of
    # what lies beyond the stack; the interpreter then says "underflow".)
    Head NOFLAGS, "GLYPH!"
GLYPHST:
    li   bb, -TERM_USR_N
    jal  glyph_addr             # ( r0 .. r7 a )
    INEST
    .byte t(VOFF), t(TOR)       # a clean black screen meanwhile
    .byte t(GPAGE), t(IWRITE)   # (I! leaves a cell alone that is not erased
    .byte t(RFROM), t(VREST)    # or that is to stay erased)
    .byte t(EXIT)

    # gpage ( r0 .. r7 a -- src dest 64 )
    # Make the new contents of the page of the character at a: a copy of
    # the page at src, in the line buffers, with the 8 rows in it.  Erase
    # the page at dest if it must be: the character changes and its place
    # is not blank.
GPAGE:
    andi yy, tos, -64                   # the page
    addi cc, rambase, RAMOFF(vid_line)  # its copy
GPAGE1:
    lw   aa, 0(yy)
    sw   aa, 0(cc)
    addi yy, yy, 4
    addi cc, cc, 4
    andi aa, yy, 63
    bnez aa, GPAGE1
    andi yy, tos, 63
    add  yy, yy, rambase        # yy + RAMOFF(vid_line): the character in the copy
    li   xx, 0                  # collects the differences
GPAGE2:
    lw   aa, 0(stack)           # r7 comes first and is the last byte
    addi stack, stack, 4
    jal  rev8
    lbu  aa, RAMOFF(vid_line) + 7(yy)
    sb   bb, RAMOFF(vid_line) + 7(yy)
    sub  aa, aa, bb
    or   xx, xx, aa
    addi yy, yy, -1
    andi aa, yy, 7
    bnez aa, GPAGE2
    addi stack, stack, -8
    addi aa, rambase, RAMOFF(vid_line)
    sw   aa, 4(stack)           # src
    andi yy, tos, -64
    sw   yy, 0(stack)           # dest
    lw   aa, 0(tos)             # the 8 bytes of the character in flash
    lw   bb, 4(tos)
    li   tos, 64
    slli xx, xx, 24             # (the bit that rev8 sets above the 8 is gone)
    beqz xx, GPAGE3             # nothing changes
    and  aa, aa, bb
    addi aa, aa, 1
    beqz aa, GPAGE3             # all 0xFF: blank
    jal  flash_erase64
GPAGE3:
    INEXT
#endif


###
###  Compiler utilities
###
#
#  New words are compiled into the RAM dictionary, RDICT .. RMAP, at CP.
#  A 16-bit cell there that refers to another place in the RAM dictionary
#  (a token, a branch target, a link field) holds (address - RAM_end), and
#  its bit in the relocation map at RMAP is set: bit (n & 7) of byte
#  (n >> 3) for cell number n.  SAVE adds the distance to flash to exactly
#  these cells.  The map bits of all cells from CP upwards are zero.


    # in:  xx = address of a cell in the RAM dictionary
    # out: aa + RAMOFF(RMAP) + rambase = address of its map byte, cc = its bit
    # clobbers: bb
mapaddr:
    sub  aa, xx, rambase
    addi aa, aa, RAM_end - RDICT
    srli aa, aa, 1              # cell number
    andi bb, aa, 7
    li   cc, 1
    sll  cc, cc, bb
    srli aa, aa, 3
    add  aa, aa, rambase
    ret

    # out: xx = CP, and there is room for a cell there     clobbers: yy
dict_room:
    lw   xx, RAMOFF(U_CP)(rambase)
    lw   yy, RAMOFF(U_SLOT)(rambase)
    bgeu xx, yy, dict_full
    ret
dict_full:
    jal  ip, NEXT_              # go on as a colon list, never to return
    .byte t(TRUE), t(ABORQ)
    .byte 9
    .ascii " RAM full"
    .balign 2, 0


    # ALLOT ( n -- )
    # Allocate n bytes of variable space in RAM.
    Head NOFLAGS, "ALLOT"
ALLOT:
    INEST
    .byte t(HERE), t(PLUS), t(DUP), t(VLIMIT), t(SWAP), t(ULESS)
    .byte t(ABORQ)
    .byte 10
    .ascii " data full"
    .byte 0
    .byte t(DP), t(STORE)
    .byte t(EXIT)

    # ( -- a )  the highest value DP may have: PAD_GAP below the end
VLIMIT:
    ICONST
    .4byte VTOP - PAD_GAP


    # H, ( w -- )
    # Compile a 16-bit integer into the RAM dictionary.
    Head NOFLAGS, "H,"
HCOMMA:
    jal  dict_room
    sh   tos, 0(xx)
    addi xx, xx, 2
    sw   xx, RAMOFF(U_CP)(rambase)
    pops
    INEXT


    # a, ( a -- )
    # Compile a reference to address a as a 16-bit cell: a token, a branch
    # target or a link.  A RAM address is encoded and marked for SAVE.
    # Its name is that of the standard word: for an execution token, as '
    # gives it, the token and the address are the same thing here.
    Head NOFLAGS, "COMPILE,"
ACOMMA:
    srli aa, tos, 29
    beqz aa, HCOMMA             # in flash: the address itself
    sub  tos, tos, rambase
    jal  dict_room
    jal  mapaddr
    lbu  bb, RAMOFF(RMAP)(aa)
    or   bb, bb, cc
    sb   bb, RAMOFF(RMAP)(aa)
    j    HCOMMA


    # a! ( a b -- )
    # Store a reference to address a in the cell at b of the RAM
    # dictionary (a forward branch is resolved).
    # Head NOFLAGS, "A!"
ASTORE:
    mv   xx, tos
    lw   yy, RAMOFF(U_CP)(rambase)
    bgeu xx, yy, ASTORE9        # not a cell of the RAM dictionary:
    addi yy, rambase, RAMOFF(RDICT)
    bltu xx, yy, ASTORE9        #   IF and THEN do not match
    lw   tos, 0(stack)
    sub  tos, tos, rambase
    jal  mapaddr
    lbu  bb, RAMOFF(RMAP)(aa)
    or   bb, bb, cc
    sb   bb, RAMOFF(RMAP)(aa)
    sh   tos, 0(xx)
    j    DDROP
ASTORE9:
    jal  ip, NEXT_
    .byte t(TRUE), t(ABORQ)
    .byte 10
    .ascii " structure"
    .byte 0


    # s, ( b u -- )
    # Compile the u characters at b as a counted string, padded to an
    # even length: a name, or the text of ." and friends.
    # Head NOFLAGS, "S,"
SCOMMA:
    lw   bb, 0(stack)           # source
    lw   xx, RAMOFF(U_CP)(rambase)
    add  aa, xx, tos
    addi aa, aa, 2
    andi aa, aa, -2             # CP afterwards
    lw   yy, RAMOFF(U_SLOT)(rambase)
    bltu yy, aa, dict_full
    sw   aa, RAMOFF(U_CP)(rambase)
    sb   zero, -1(aa)           # the padding, if any
    sb   tos, 0(xx)             # count
SCOMMA1:
    beqz tos, DDROP
    lbu  cc, 0(bb)
    sb   cc, 1(xx)
    addi bb, bb, 1
    addi xx, xx, 1
    addi tos, tos, -1
    j    SCOMMA1


    # cp! ( a -- )
    # Set CP to a and clear the relocation map from there on.
    # Head NOFLAGS, "CP!"
CPSTO:
    sw   tos, RAMOFF(U_CP)(rambase)
    mv   xx, tos
    addi yy, rambase, RAMOFF(RMAP)
CPSTO1:
    bgeu xx, yy, DROP
    jal  mapaddr
    lbu  bb, RAMOFF(RMAP)(aa)
    xori cc, cc, -1
    and  bb, bb, cc
    sb   bb, RAMOFF(RMAP)(aa)
    addi xx, xx, 2
    j    CPSTO1


    # , ( w -- )
    # Compile a 32-bit integer into the RAM dictionary.
    Head NOFLAGS, ","
COMMA:
    INEST
    .byte t(DUP), t(HCOMMA)                         # lower  16 bit
    .byte t(DOLIT), l(16), t(RSHIFT), t(HCOMMA)     # higher 16 bit
    .byte t(EXIT)


    # COMPILE ( -- )
    # Compile the next address in colon list to code dictionary.
    # (Only used by the kernel: that address is always one in flash.)
    # Head COMPO, "COMPILE"
COMPI:
    INEST
    .byte t(RFROM), t(DUP), t(HAT), t(HCOMMA)   # compile address
    .byte t(TWOP), t(TOR)                       # adjust return address
    .byte t(EXIT)


    # LITERAL ( w -- )
    # Compile tos to code dictionary as an integer literal
    # Features automatic selection of 16-bit or 32-bit literal
    #   Note: Maybe the 16-bit unsigned literal part is not as useful as
    #         it seems at first glance because it covers only literals
    #         in the range from 32768 to 65535. How often do you need those?
    Head IMEDD, "LITERAL"
LITER:
    INEST
    .byte t(DUP), t(DOLIT32), ll(65536), t(ULESS),  t(QBRAN), t(LITER1)
    # fits in 16-bit unsigned literal
    .byte t(COMPI), t(DOLITU), t(HCOMMA)
    .byte t(EXIT)
LITER1:
    .byte t(DUP), t(DOLIT32), ll( 32768), t(LESS),  t(QBRAN), t(LITER2)
    .byte t(DUP), t(DOLIT32), ll(-32769), t(GREAT), t(QBRAN), t(LITER2)
     # fits in 16-bit signed literal
    .byte t(COMPI), t(DOLIT), t(HCOMMA)
    .byte t(EXIT)
LITER2:
    # needs 32-bit literal
    .byte t(COMPI), t(DOLIT32), t(COMMA)
    .byte t(EXIT)


    # $," ( -- )
    # Compile a literal string up to next " .
    # Head NOFLAGS, "$,\""
STRCQ:
    INEST
    .byte t(DOLIT), l('"')
    .byte t(PARSE)      # the string, where it stands in the input buffer
    .byte t(SCOMMA)
    .byte t(EXIT)


###
###  Structures
###


    # FOR ( -- a )
    # Start a FOR-NEXT loop structure in a colon definition.
    Head IMEDD, "FOR"
FOR:
    INEST
    .byte t(COMPI), t(TORF), t(BEGIN)
    .byte t(EXIT)


    # BEGIN ( -- a )
    # Start an infinite or indefinite loop structure.
    Head IMEDD, "BEGIN"
BEGIN:
    INEST
    .byte t(CP), t(AT)
    .byte t(EXIT)


    # NEXT ( a -- )
    # Terminate a FOR-NEXT loop structure.
    Head IMEDD, "NEXT"
NEXT:
    INEST
    .byte t(COMPI), t(DONXT), t(ACOMMA)
    .byte t(EXIT)


    # UNTIL ( a -- )
    # Terminate a BEGIN-UNTIL indefinite loop structure.
    Head IMEDD, "UNTIL"
UNTIL:
    INEST
    .byte t(COMPI), t(QBRAN), t(ACOMMA)
    .byte t(EXIT)


    # AGAIN ( a -- )
    # Terminate a BEGIN-AGAIN infinite loop structure.
    Head IMEDD, "AGAIN"
AGAIN:
    INEST
    .byte t(COMPI), t(BRAN), t(ACOMMA)
    .byte t(EXIT)


    # IF ( -- A )
    # Begin a conditional branch structure.
    Head IMEDD, "IF"
IFF:
    INEST
    .byte t(COMPI), t(QBRAN), t(BRAN), t(AHEAD1)

    # ( -- A )  the place of a forward branch, and room for its address
MARKF:
    INEST
AHEAD1:
    .byte t(BEGIN)
    .byte t(DOLIT), l(0), t(HCOMMA)
    .byte t(EXIT)


    # AHEAD ( -- A )
    # Compile a forward branch instruction.
    # (Left out: it had no name and nothing used it.)
    # Head IMEDD, "AHEAD"
#AHEAD:
#   INEST
#   .byte t(COMPI), t(BRAN), t(BRAN), t(AHEAD1)


    # REPEAT  ( A a -- )
    # Terminate a BEGIN-WHILE-REPEAT indefinite loop.
    Head IMEDD, "REPEAT"
REPEA:
    INEST
    .byte t(COMPI), t(BRANR), t(ACOMMA)
    .byte t(BRAN), t(THENN+2)


    # THEN ( A -- )
    # Terminate a conditional branch structure.
    Head IMEDD, "THEN"
THENN:
    INEST
    .byte t(BEGIN), t(SWAP), t(ASTORE)
    .byte t(EXIT)


    ## endif ( A -- )    \ An alias for THEN
    Head IMEDD, "ENDIF"
ENDIF:
    j THENN


    # AFT ( a -- a A )
    # Jump to THEN in a FOR-AFT-THEN-NEXT loop the first time through.
    Head IMEDD, "AFT"
AFT:
    INEST
    .byte t(DROP), t(COMPI), t(BRANA), t(MARKF), t(BEGIN), t(SWAP)
    .byte t(EXIT)


    # ELSE    ( A -- A )
    # Start the false clause in an IF-ELSE-THEN structure.
    Head IMEDD, "ELSE"
ELSEE:
    INEST
    .byte t(COMPI), t(BRANE), t(MARKF), t(SWAP)
    .byte t(BRAN), t(THENN+2)


    # WHILE ( a -- A a )
    # Conditional branch out of a BEGIN-WHILE-REPEAT loop.
    Head IMEDD, "WHILE"
WHILE:
    INEST
    .byte t(COMPI), t(QBRANW), t(MARKF), t(SWAP)
    .byte t(EXIT)


    # ABORT" ( -- ; <string> )
    # Conditional abort with an error message.
    Head IMEDD, "ABORT\""
ABRTQ:
    INEST
    .byte t(COMPI), t(ABORQ), t(STRCQ)
    .byte t(EXIT)


    # $" ( -- ; <string> )
    # Compile an inline string literal.
    Head IMEDD, "$\""
STRQ:
    INEST
    .byte t(COMPI), t(STRQP), t(STRCQ)
    .byte t(EXIT)


    # ." ( -- ; <string> )
    # Compile an inline string literal to be typed out at run time.
    Head IMEDD, ".\""
DOTQ:
    INEST
    .byte t(COMPI), t(DOTQP), t(STRCQ)
    .byte t(EXIT)


###
###  DO loops
###
#
#  DO compiles (do) and a cell with the address behind the loop, LOOP and
#  +LOOP compile their run time word and the address of the loop body.
#  While the loop runs, the return stack holds, from the top: the index,
#  the limit, and the address behind the loop, which is what LEAVE needs.


    # (do) ( limit index -- )
    # Head COMPO, "(DO)"
DODO:
    lh   aa, 0(ip)          # where LEAVE goes
    addi ip, ip, 2
    bgez aa, DODO1
    add  aa, aa, rambase
DODO1:
    lw   bb, 0(stack)       # limit
    addi sp, sp, -12
    sw   aa, 8(sp)
    sw   bb, 4(sp)
    sw   tos, 0(sp)
    j    DDROP


    # (?do) ( limit index -- )
    # Head COMPO, "(?DO)"
DOQDO:
    lw   aa, 0(stack)
    bne  aa, tos, DODO
    lw   tos, 4(stack)      # nothing to do: skip the loop
    addi stack, stack, 8
    j    BRAN


    # (loop) ( -- )
    # Head COMPO, "(LOOP)"
DOLOOP:
    lw   aa, 0(sp)
    lw   bb, 4(sp)
    addi aa, aa, 1
    sw   aa, 0(sp)
    bne  aa, bb, BRAN
DOLOOP1:
    addi sp, sp, 12         # done: discard the loop parameters
    j    SKIP


    # (+loop) ( n -- )
    # The loop ends when the index crosses the border between limit-1
    # and limit, in either direction.
    # Head COMPO, "(+LOOP)"
DOPLOOP:
    lw   aa, 0(sp)
    lw   bb, 4(sp)
    sub  bb, aa, bb         # index - limit, before
    add  aa, aa, tos
    sw   aa, 0(sp)
    add  cc, bb, tos        # index - limit, after
    xor  bb, bb, cc         # the sign changed ...
    xor  cc, cc, tos        # ... into that of the step
    xori cc, cc, -1
    and  bb, bb, cc
    pops
    bgez bb, BRAN
    j    DOLOOP1


    # LEAVE ( -- )
    # Leave the innermost DO loop at once.
    Head COMPO, "LEAVE"
LEAVE:
    lw   ip, 8(sp)
    addi sp, sp, 12
    INEXT


    # UNLOOP ( -- )
    # Discard the parameters of the innermost DO loop (before EXIT).
    Head COMPO, "UNLOOP"
UNLOOP:
    addi sp, sp, 12
    INEXT


    # J ( -- n )
    # Index of the next outer DO loop.
    Head NOFLAGS, "J"
JAY:
    pushs
    lw   tos, 12(sp)
    INEXT


    # DO ( -- A )
    # Start a DO-LOOP structure: ( limit index -- ) at run time.
    Head IMEDD, "DO"
DO:
    INEST
    .byte t(COMPI), t(DODO), t(BRAN), t(AHEAD1)


    # ?DO ( -- A )
    # As DO, but the loop is skipped if limit and index are equal.
    Head IMEDD, "?DO"
QDO:
    INEST
    .byte t(COMPI), t(DOQDO), t(BRAN), t(AHEAD1)


    # LOOP ( A -- )
    # Terminate a DO-LOOP structure.
    Head IMEDD, "LOOP"
LOOP:
    INEST
    .byte t(COMPI), t(DOLOOP)
LOOP1:
    .byte t(DUP), t(TWOP), t(ACOMMA)    # back to the loop body
    .byte t(BRAN), t(THENN+2)           # and the address for LEAVE


    # +LOOP ( A -- )
    # Terminate a DO-+LOOP structure: ( n -- ) at run time.
    Head IMEDD, "+LOOP"
PLOOP:
    INEST
    .byte t(COMPI), t(DOPLOOP), t(BRAN), t(LOOP1)


###
###  Colon compiler
###


    # ?UNIQUE ( a -- a )
    # Display a warning message if the word already exists.
    # Head NOFLAGS, "?UNIQUE"
UNIQU:
    INEST
    .byte t(DUP), t(NAMEQ)               # ?name exists
    .byte t(QBRAN), t(UNIQ1)             # redefinitions are OK
    .byte t(DOTQP)
    .byte 7
    .ascii " reDef "                     # but warn the user
    .byte t(OVER), t(COUNT), t(TYPEE)    # just in case its not planned
UNIQ1:
    .byte t(DROP)
    .byte t(EXIT)


    # $,n ( na -- )
    # Build a new dictionary name using the string at na.
    # Head NOFLAGS, "$,n"
SNAME:
    INEST
    .byte t(DUP), t(CAT)                   # ?null input
    .byte t(QBRAN), t(SNAM1)
    .byte t(UNIQU)                         # ?redefinition
    .byte t(BRAN), t(SNAME2+2)

    # ( na -- )  the same without the checks
SNAME2:
    INEST
    .byte t(LAST), t(AT), t(ACOMMA)        # save na for vocabulary link
    .byte t(CP), t(AT), t(LAST), t(STORE)
    .byte t(COUNT), t(SCOMMA)              # fill name field
    .byte t(EXIT)
SNAM1:
    .byte t(STRQP)
    .byte 5
    .ascii " name"    # null input
    .byte t(ERROR)


    # $COMPILE ( a -- )
    # Compile next word to code dictionary as a token or literal.
    # Head NOFLAGS, "$COMPILE"
SCOMP:
    INEST
    .byte t(NAMEQ), t(QDUP)                    # ?defined
    .byte t(QBRAN), t(SCOM2)
    .byte t(DUP), t(HAT), t(DOLIT), l(IMEDD), t(ANDD)  # ?immediate
    .byte t(QBRAN), t(SCOM1)
    .byte t(DROP), t(EXECU), t(EXIT)           # its immediate, execute
SCOM1:
    .byte t(CCALL), t(EXIT)                    # its not immediate, compile
SCOM2:
    .byte t(NUMBQ)                             # try to convert to number
    .byte t(QBRAN), t(SCOM3)
    .byte t(AMPQ), t(SCOM4)                    # &number: compile it as a token
    .byte t(LITER), t(EXIT)                    # compile number as integer
SCOM3:
    .byte t(ERROR)                             # error
SCOM4:
    .byte t(ACOMMA), t(EXIT)


    # call, ( ca na -- )
    # Compile a call of the word na.  A word with a slot is called through
    # it - but not by the word that is taking this slot over: inside its
    # own definition the name means the version before, which is called
    # at its address like any word without a slot.
CCALL:
    lbu  aa, 0(tos)
    pops
    andi aa, aa, SLOTT
    beqz aa, ACOMMA
    lh   bb, -2(tos)            # the token of its slot
    lw   xx, RAMOFF(U_LAST)(rambase)
    jal  dict_cfa
    lh   cc, -2(aa)             # that of the word being defined
    beq  cc, bb, ACOMMA
    mv   tos, bb
    j    HCOMMA


    # OVERT ( -- )
    # Link a new word into the current vocabulary.
    # Head NOFLAGS, "OVERT"
OVERT:
     INEST
    .byte t(LAST), t(AT), t(CNTXT), t(STORE)
    .byte t(EXIT)


    # ; ( -- )
    # Terminate a colon definition.
    Head IMEDD+COMPO, ";"
SEMIS:
    INEST
    .byte t(LBRAC)                        # (first: if the EXIT does not fit,
    .byte t(COMPI), t(EXIT), t(OVERT)     #   ABANDON has no text to skip)
    .byte t(REBUILD)                      # its slot now leads to this word
    .byte t(EXIT)


    # RECURSE ( -- )
    # Compile a call of the word that is being defined.  (Its name is
    # found only when it is complete: ": G G 1+ ;" calls the G before.)
    Head IMEDD+COMPO, "RECURSE"
RECUR:
    INEST
    .byte t(LAST), t(AT), t(NAMET), t(ACOMMA)
    .byte t(EXIT)


    # ] ( -- )
    # Start compiling the words in the input stream.
    Head NOFLAGS, "]"
RBRAC:
    INEST
    .byte t(DOLIT), t(SCOMP), t(TEVAL), t(STORE)
    .byte t(EXIT)


    # : ( -- ; <string> )
    # Start a new colon definition using next word as its name.
    Head NOFLAGS, ":"
    # If the name is that of a colon word of the user, the new word takes
    # over its slot in the call table: from its ";" on, every word that
    # calls the old one calls the new one (see "The call table").
COLON:
     INEST
    .byte t(RBRAC)                        # (first: see ABANDON)
    .byte t(TOKEN), t(DUP), t(NAMEQ), t(CSLOT)  # ( na token f )
    .byte t(QBRAN), t(COLON1)
    .byte t(DOTQP)
    .byte 8
    .ascii " change "                     # (not "reDef": it replaces)
    .byte 0
    .byte t(OVER), t(COUNT), t(TYPEE)
    .byte t(SWAP), t(SNAME2), t(BRAN), t(COLON2)
COLON1:
    .byte t(SWAP), t(SNAME)
COLON2:
    .byte t(SLOTC)
    .byte t(DOLIT), l(0x9202), t(HCOMMA)  # opcode of c.jalr x4 (call INEST)
    .byte t(EXIT)

    # ( na ca na' | na na 0 -- na token f )
    # The slot for a new colon word with the name na: that of the colon
    # word that has the name now (f true), else the next free one.
CSLOT:
    lw   aa, 0(stack)
    beqz tos, CSLOT1
    lbu  bb, 0(tos)
    andi bb, bb, SLOTT
    li   tos, -1
    lh   aa, -2(aa)
    bnez bb, CSLOT2
CSLOT1:
    lw   aa, RAMOFF(U_SLOT)(rambase)
    sub  aa, aa, rambase
    addi aa, aa, 1
    li   tos, 0
CSLOT2:
    sw   aa, 0(stack)
    INEXT

    # ( token -- )
    # Mark the word that is being built as one with a slot, and compile
    # the cell with the slot's token behind its name.
SLOTC:
    lw   xx, RAMOFF(U_LAST)(rambase)
    lbu  aa, 0(xx)
    ori  aa, aa, SLOTT
    sb   aa, 0(xx)
    j    HCOMMA


###
###  The call table
###
#
#  Every colon word that the user defines has a slot: 16 bits of RAM that
#  hold where the word is, as a token.  The slots are at the top of the
#  room of the RAM dictionary and grow down from RMAP, towards the
#  dictionary; U_SLOT is the next free one, and the dictionary ends there
#  (dict_room).  A call of such a word is compiled as the token of its
#  slot (CCALL, NEXT_), and that token is also kept behind the word's name
#  (SLOTT), in RAM and in flash.
#
#  ": NAME ... ;" for a NAME that is a colon word of the user gives the new
#  word the old one's slot.  The table is made anew from the dictionary
#  (REBUILD: newest word first, the first one found for a slot gets it)
#  at the end of every colon definition, by EMPTY, and with that after
#  SAVE, at start and when a marker is removed.  So a word that was
#  replaced is replaced for all its callers, in RAM and in flash, compiled
#  before or after; EMPTY brings back what was saved, SAVE makes the
#  change last.  The old word stays where it is, unused.
#
#  ' gives the address of the word as it is now, EXECUTE runs that one.
#  A word of the kernel has no slot: a new word with its name is found
#  instead of it from then on, as in any Forth ("reDef").


    # rebuild ( -- )
    # Set up the call table from the dictionary.
REBUILD:
    lw   xx, RAMOFF(U_CP)(rambase)      # all that is not dictionary: zero
    addi yy, rambase, RAMOFF(RMAP)
REBU1:
    bgeu xx, yy, REBU2
    sh   zero, 0(xx)
    addi xx, xx, 2
    j    REBU1
REBU2:                                  # yy = the lowest slot so far
    lw   xx, RAMOFF(U_CONTEXT)(rambase)
    la   cc, CTOP
REBU3:
    bltu xx, cc, REBU7                  # the words of the kernel: done
    lbu  aa, 0(xx)
    andi aa, aa, SLOTT
    beqz aa, REBU6
    jal  dict_cfa
    lh   bb, -2(aa)
    add  bb, bb, rambase                # its slot, + 1
    lh   t1, -1(bb)
    bnez t1, REBU5                      # a newer word has it
    srli t1, aa, 29
    beqz t1, REBU4
    sub  aa, aa, rambase                # (a word in RAM)
REBU4:
    sh   aa, -1(bb)
REBU5:
    addi bb, bb, -1
    bgeu bb, yy, REBU6
    mv   yy, bb
REBU6:
    jal  dict_next
    j    REBU3
REBU7:
    addi yy, yy, -2
    sw   yy, RAMOFF(U_SLOT)(rambase)
    INEXT


    # current ( ca na | ca 0 -- ca' )
    # The word that is called now where the word ca, with the name na, was
    # compiled: the one that has its slot, or ca itself.
CURRENT:
    mv   xx, tos
    pops
    beqz xx, CURR1
    lbu  bb, 0(xx)
    andi bb, bb, SLOTT
    beqz bb, CURR1
    lh   aa, -2(tos)
    add  aa, aa, rambase
    lh   tos, -1(aa)
    bgez tos, CURR1
    add  tos, tos, rambase
CURR1:
    INEXT


###
###  Defining words
###


    # HEADER ( -- ; <string> )
    # Compile a new array entry without allocating code space.
    # (OVERT is left to the caller, when the word is complete.)
    # Head NOFLAGS, "HEADER"
HEADER:
    INEST
    .byte t(TOKEN), t(SNAME)
    .byte t(DOLIT), l(0x9282), t(HCOMMA)  # opcode of c.jalr x5 (call ICONST)
    .byte t(EXIT)


    # CODE ( -- ; <string> )
    # Start a word in machine code: the header alone.  The opcodes follow
    # with H, (16 bits) and , (32 bits), END-CODE ends the word.  They are
    # kept as they are when SAVE moves the word to flash (H, and , do not
    # mark anything for relocation), so the code must not depend on where
    # it stands.  Registers: see the list at the top (x1, x6, x11..x15 are
    # free; sp must be valid at every instruction).
    Head NOFLAGS, "CODE"
CODE:
    INEST
    .byte t(TOKEN), t(SNAME)
    .byte t(EXIT)


    # END-CODE ( -- )
    # End a word in machine code: compile the jump to the inner
    # interpreter and link the word into the dictionary.
    Head NOFLAGS, "END-CODE"
ENDCODE:
    INEST
    .byte t(DOLIT), l(0x8182), t(HCOMMA)  # opcode of c.jr x3 (INEXT)
    .byte t(OVERT)
    .byte t(EXIT)


    # CREATE ( -- ; <string> )
    # Compile a new RAM array entry without allocating code space.
    Head NOFLAGS, "CREATE"
CREAT:
    INEST
    .byte t(HERE), t(ALIGNED), t(DP), t(STORE)
    .byte t(HEADER), t(HERE)
CREAT1:
    .byte t(COMMA), t(OVERT)
    .byte t(EXIT)


    # icreate ( -- ; <string> )  # wost++2025-10-25
    # Compile a new array entry whose data follows in the dictionary
    # (H, , C,) and goes to flash with SAVE.  The word returns the address
    # of the data, wherever the dictionary is.  The data starts at a
    # multiple of 4 (and stays there: SAVE moves by multiples of 4), so @
    # can be used on it; for that, an unused 16-bit cell is put in front
    # of the header where necessary.
    Head NOFLAGS, "ICREATE"
ICREAT:
    INEST
    .byte t(TOKEN)
    .byte t(DUP), t(CAT), t(ONEP), t(HALIGNED), t(CP), t(AT), t(PLUS)
    .byte t(DOLIT), l(2), t(ANDD), t(QBRAN), t(ICRE1)   # link 2 + name + code 4
    .byte t(BRAN), t(ICRE2)
ICRE1:
    .byte t(DOLIT), l(0), t(HCOMMA)
ICRE2:
    .byte t(SNAME)
    .byte t(DOLIT), l(0x9202), t(HCOMMA)  # opcode of c.jalr x4 (call INEST)
    .byte t(DOLIT), t(DOVAR), t(HCOMMA)
    .byte t(OVERT)
    .byte t(EXIT)

    # ( -- a )  run time routine of ICREATE: the address behind this token
DOVAR:
    pushs
    mv   tos, ip
    j    EXIT


    # CONSTANT ( n -- ; <string> )
    # Compile a new constant.
    Head NOFLAGS, "CONSTANT"
CONST:
    INEST
    .byte t(HEADER), t(BRAN), t(CREAT1)


    # VARIABLE ( -- ; <string> )
    # Compile a new variable
    Head NOFLAGS, "VARIABLE"
VARIA:
    INEST
    .byte t(HERE), t(ALIGNED), t(DP), t(STORE)
    .byte t(HEADER), t(HERE), t(COMMA)
    .byte t(DOLIT), l(4), t(ALLOT)         # 32 bit in RAM
    .byte t(OVERT)
    .byte t(EXIT)


###
###  Tools
###


    # ' ( -- ca )
    # Search context vocabularies for the next word in input stream.
    Head NOFLAGS, "'"
TICK:
    INEST
    .byte t(TOKEN), t(NAMEQ)   # ?defined
    .byte t(QBRAN), t(TICK1)
    .byte t(EXIT)              # yes, push code address
TICK1:
    .byte t(ERROR)             # no, error


.equ DUMP_COLS, (VID_COLS - 5) / 3      # bytes per line: 8 (31 columns) or 6 (23)

    # DUMP ( a -- )
    # Dump 8 lines of bytes from a, in hexadecimal; each line starts with
    # the low 16 bits of its address.
    Head NOFLAGS, "DUMP"
DUMP:
    INEST
    .byte t(BASE), t(AT), t(TOR), t(HEX)     # Always display in hexadecimal
    .byte t(DOLIT), l(7), t(TOR)             # start count down loop
DUMP1:
    .byte t(CR), t(DUP), t(DOLITU), l(0xffff), t(ANDD)
    .byte t(DOLIT), l(4), t(UDOTR)
    .byte t(DOLIT), l(DUMP_COLS-1), t(TOR)
DUMP2:
    .byte t(COUNT), t(DOLIT), l(3), t(UDOTR)
    .byte t(DONXT), t(DUMP2)                # loop till done
    .byte t(DONXT), t(DUMP1)                # loop till done
    .byte t(DROP)
    .byte t(RFROM), t(BASE), t(STORE)       # restore radix
    .byte t(EXIT)


    # .S ( ... -- ... )
    # Display the contents of the data stack.
    Head NOFLAGS, ".S"
DOTS:
    INEST
    .byte t(CR), t(DEPTH)          # stack depth
    .byte t(TOR)                   # start count down loop
    .byte t(BRAN), t(DOTS2)        # skip first pass
DOTS1:
    .byte t(RAT), t(PICK), t(DOT)  # index stack, display contents
DOTS2:
    .byte t(DONXT), t(DOTS1)       # loop till done
    .byte t(DOTQP)
    .byte 4
    .ascii " <sp"
    .byte 0
    .byte t(EXIT)


    # >NAME ( ca -- na | F )
    # Convert code address to a name address.
    # Head NOFLAGS, ">NAME"
TNAME:
    lw   xx, RAMOFF(U_CONTEXT)(rambase)
    jal  dict_cfa
TNAM1:
    beqz xx, TNAM2
    beq  aa, tos, TNAM2
    jal  dict_next
    j    TNAM1
TNAM2:
    mv   tos, xx
    INEXT

    # Steps through the dictionary, for >NAME and VSIZE     (return to ra)
    #   dict_next:  xx = the name before the name xx, 0 if there is none
    #   dict_cfa:   aa = the code address of the name xx
dict_next:
    lh   xx, -2(xx)             # link: 0 at the end, negative for RAM
    bgez xx, dict_cfa
    add  xx, xx, rambase
dict_cfa:
    lbu  aa, 0(xx)
    andi aa, aa, 0x3f           # length, + SLOTT
    addi aa, aa, -SLOTT
    bgez aa, 1f                 # a word with a slot: one cell more
    addi aa, aa, SLOTT - 2
1:  add  aa, aa, xx
    addi aa, aa, 4
    andi aa, aa, -2
    ret


    # ncount ( na -- b u )
    # The name at a name address, without the lexicon bits.
    # (.ID was this and TYPE.  It is left out: nothing used it any more.)
NCOUNT:
    INEST
    .byte t(COUNT), t(DOLIT), l(0x1F), t(ANDD)
    .byte t(EXIT)


    # nl ( -- )    nl0 ( -- )
    # New line for the listings (WORDS, SEE).  When a screen is full it
    # waits for a key, with an arrow down (character 127) in the first
    # column of the bottom row as the sign that there is more; Esc ends
    # the listing and returns to the interpreter.
    # TEMP counts the lines since the last stop.
NL0:
    INEST
    .byte t(DOLIT), l(0), t(TEMP), t(STORE)     # the first line of a listing
    .byte t(BRAN), t(NL+2)
NL:
    INEST
    .byte t(CR)
    .byte t(DOLIT), l(1), t(TEMP), t(PSTOR)
    .byte t(TEMP), t(AT), t(DOLIT), l(VID_ROWS-1), t(LESS), t(QBRAN), t(NL1)
    .byte t(EXIT)
NL1:
    .byte t(DOLIT), l(1), t(TEMP), t(STORE)
    .byte t(DOLIT), l(127), t(EMIT)             # an arrow down: there is more
    .byte t(KEY)
    .byte t(DOLIT), l(CRR), t(DUP), t(EMIT)     # take the arrow away again
    .byte t(SPACE), t(EMIT)
    .byte t(DOLIT), l(27), t(XORR), t(QBRAN), t(NL2)
    .byte t(EXIT)
NL2:
    .byte t(SPSTO), t(QUIT)

    # room ( n -- )
    # Start a new line if a word of n characters and a blank do not fit
    # on this one (the last column stays free: writing there would scroll).
ROOM:
    INEST
    .byte t(DOLIT32), ll(term_col), t(CAT), t(PLUS)
    .byte t(DOLIT), l(VID_COLS-2), t(GREAT), t(QBRAN), t(ROOM1)
    .byte t(NL)
ROOM1:
    .byte t(EXIT)


    # WORDS ( -- )
    # Display the names in the context vocabulary, newest first.  Names
    # are not split at the right margin.  When a screen is full the
    # listing waits for a key; Esc ends it.
    Head NOFLAGS, "WORDS"
WORDS:
    INEST
    .byte t(CNTXT), t(AT)                     # only in context
    .byte t(NL0)
WORS1:
    .byte t(DUP), t(NCOUNT), t(DUP), t(ROOM)
    .byte t(SPACE), t(TYPEE)                  # display a name
    .byte t(TWOM), t(AAT)                     # the next one
    .byte t(QDUP), t(QBRAN), t(WORS2)
    .byte t(BRAN), t(WORS1)
WORS2:
    .byte t(CR)
    .byte t(EXIT)


###
###  SEE, the decompiler
###
#
#  This Forth keeps no source text, so SEE prints a definition back from
#  its compiled form, as text that can be typed in again:
#
#    : NAME word word ... ;
#    123 CONSTANT NAME
#    VARIABLE NAME \ 7           a variable and, as a comment, its value
#    CREATE NAME 12 ALLOT \ 7    a word of CREATE: its size (the distance
#                                to the next word in the variable space,
#                                or to HERE), and its first cell
#    ICREATE NAME 1 H, 2 H,      a table of ICREATE: its 16-bit cells
#    CODE NAME 1234 H, END-CODE  machine code: its 16-bit cells
#    MARKER NAME                 a marker
#    kernel                      a word of the kernel: those are not listed
#
#  LIST does this for all words that are not saved yet, or for all from a
#  given word on.
#
#  Numbers are in the current BASE.  Lines break between words; when the
#  screen is full the listing waits for a key (Esc ends it).
#
#  In a colon definition numbers come back as numbers, strings as
#  ." text" $" text" ABORT" text", and the branches as the words that
#  compiled them.  The compiler helps: WHILE, ELSE, REPEAT, AFT and FOR
#  compile run time words of their own (QBRANW BRANE BRANR BRANA TORF: the
#  same code under another address), so every branch says what it was;
#  ?BRANCH is IF or, backwards, UNTIL, and BRANCH backwards is AGAIN.
#  THEN and BEGIN compile nothing.  SEE prints, in front of each word,
#    THEN   for every forward branch that ends there, less the one that
#           an ELSE or REPEAT right in front of it has resolved, and
#    BEGIN  for every branch back to it (UNTIL AGAIN REPEAT NEXT), less
#           the loop that a FOR or AFT in front of it has opened.
#  DO ?DO LOOP +LOOP keep their addresses to themselves.  What was
#  compiled by these words on this machine comes back word for word.
#
#  A call of the word itself is shown as RECURSE.  A word that has no name,
#  or whose name now finds a newer word, is shown as &$1234: its address
#  in hex with the prefix that makes the interpreter take it for that word
#  (for a word in flash this can be typed in again; a word in RAM moves
#  when it is saved).
#
#  Only what the compiler lays down is understood: the tokens of words,
#  and the run time words of see_tab with what follows them.  A token put
#  in by hand ("&", COMPILE, or H,) is shown like any word, also if it is
#  an immediate word or one that takes something from the colon list; and
#  a definition ends with the EXIT that no branch jumps over, which ; has
#  compiled.


    # ( -- )  the words that SEE knows: kinds 1..19
see_tab:
    .byte t(DOLITU), t(DOLIT), t(DOLIT32)       #  1..3   + a number
    .byte t(DOTQP), t(STRQP), t(ABORQ)          #  4..6   + a string
    .byte t(QBRAN), t(BRAN), t(QBRANW)          #  7..13  + an address: the
    .byte t(BRANE), t(BRANR), t(BRANA), t(DONXT)        # branches of IF etc.
    .byte t(DOLOOP), t(DOPLOOP), t(DODO), t(DOQDO)      # 14..17  + an address
    .byte t(TORF), t(EXIT)                              # 18..19
see_tab_end:

    # what SEE prints for them: kind 4 and up, then number 20 and up
.equ K_UNTIL, 20        # ?BRANCH back: kind + 13
.equ K_AGAIN, 21        # BRANCH back:  kind + 13
.equ K_THEN,  22
.equ K_BEGIN, 23
.equ K_EXIT,  24
.equ K_RECUR, 25
see_kw_tab:
    .byte t(DOTQ), t(STRQ), t(ABRTQ)
    .byte t(IFF), t(IFF), t(WHILE)             # (8 forward has no word)
    .byte t(ELSEE), t(REPEA), t(AFT), t(NEXT)
    .byte t(LOOP), t(PLOOP), t(DO), t(QDO)
    .byte t(FOR), t(SEMIS)
    .byte t(UNTIL), t(AGAIN), t(THENN), t(BEGIN), t(EXIT), t(RECUR)

    # Take the word at yy apart.                        (returns to t1)
    # out: aa = kind (0: none of see_tab), bb = the number, the address of
    #      the string or the branch target, cc = its code address,
    #      yy = the next word                           clobbers: xx
see_step:
    lh   cc, 0(yy)
    addi yy, yy, 2
    la   xx, see_tab_end
    li   aa, 19
1:  addi xx, xx, -2
    lh   bb, 0(xx)
    beq  bb, cc, 2f
    addi aa, aa, -1
    bnez aa, 1b
2:  bgez cc, 3f
    add  cc, cc, rambase
    andi xx, cc, 1
    beqz xx, 3f
    lh   cc, -1(cc)             # a call through a slot: the word it has
    bgez cc, 3f
    add  cc, cc, rambase
3:  addi xx, aa, -1
    sltiu xx, xx, 17
    beqz xx, 4f                 # nothing behind it
    lh   bb, 0(yy)
    addi yy, yy, 2
    addi xx, aa, -4
    bltz xx, 5f
    addi xx, aa, -7
    bgez xx, 6f
    addi bb, yy, -2             # a string: skip it
    lbu  xx, 0(bb)
    add  yy, bb, xx
    addi yy, yy, 2
    andi yy, yy, -2
4:  jr   t1
5:  addi xx, aa, -2             # a number: 16 bit unsigned, signed, 32 bit
    beqz xx, 4b
    slli bb, bb, 16
    srli bb, bb, 16
    bltz xx, 4b
    lhu  xx, 0(yy)
    addi yy, yy, 2
    slli xx, xx, 16
    or   bb, bb, xx
    jr   t1
6:  bgez bb, 4b                 # an address
    add  bb, bb, rambase
    jr   t1

    # Walk through the whole definition and count the branches (kinds
    # 7..13) to the address in 8(sp), where SEE is.     (returns to ra)
    # out: aa = those in front of it + 256 * those from there on,
    #      xx = the end of the definition: the address of the EXIT that no
    #      branch jumps over (or of a kind above 19)
    # clobbers: bb cc yy t1 tos ip (the caller has saved ip)
see_scan:
    lw   yy, 8(sp)
    mv   tos, yy                # the farthest forward branch so far
    li   ip, 0
1:  jal  t1, see_step
    addi xx, aa, -7
    bltz xx, 1b
    addi xx, aa, -18
    bgez xx, 3f
    bgeu tos, bb, 5f
    mv   tos, bb
5:  addi xx, aa, -14
    bgez xx, 1b
    lw   xx, 4(sp)
    bne  bb, xx, 1b
    addi ip, ip, 1
    bgeu xx, yy, 1b
    addi ip, ip, 255
    j    1b
3:  beqz xx, 1b                 # FOR
    addi xx, aa, -19
    bnez xx, 4f
    addi xx, yy, -2             # EXIT
    bltu xx, tos, 1b
4:  addi xx, yy, -2
    mv   aa, ip
    ret

    # see1 ( -- )
    # The rest of SEE for a colon definition: finds what to print next,
    # ( [s] x ), and goes on with one of the four colon lists at see_do,
    # which print it and come back here.  Behind the end of the definition
    # it leaves SEE, as EXIT would.  It keeps three cells on the return
    # stack, above the name address that SEE has there:
    #   0(sp) the THENs and BEGINs still to print here: n + 256 * n; or,
    #         not counted yet, -512, +1 when one THEN and +256 when one
    #         BEGIN is done by the word before
    #   4(sp) where it is in the definition; 0 behind the end
    #   8(sp) where the definition starts
SEE1:
    lw   yy, 4(sp)
    beqz yy, see_end
    pushs
    lw   tos, 0(sp)
    bgez tos, 2f
    jal  see_scan
    lw   xx, 0(sp)
    andi tos, xx, 1
    sub  aa, aa, tos            # one THEN is done
    srli tos, aa, 8
    beqz tos, 1f
    andi xx, xx, 0x100
    sub  aa, aa, xx             # one BEGIN is done
1:  mv   tos, aa
2:  andi xx, tos, 255
    li   aa, K_THEN
    addi tos, tos, -1
    bnez xx, see_kw
    li   aa, K_BEGIN
    addi tos, tos, -255
    bgez tos, see_kw
    lw   yy, 4(sp)              # nothing: the word here
    jal  t1, see_step
    sw   yy, 4(sp)
    addi xx, aa, -19
    bnez xx, 3f
    jal  see_scan               # EXIT: is it the end?
    lw   yy, 4(sp)
    addi yy, yy, -2
    li   aa, K_EXIT
    bne  xx, yy, 3f
    li   aa, 19                 # ";"
    sw   zero, 4(sp)
3:  li   tos, -512
    mv   xx, bb                 # (for a number)
    mv   bb, cc
    li   cc, 0
    beqz aa, 8f                 # a word like any other
    mv   bb, xx
    li   cc, 4
    addi xx, aa, -4
    bltz xx, see_out            # a number
    addi xx, aa, -7
    bgez xx, 4f
    addi stack, stack, -4       # a string
    sw   bb, 0(stack)
    li   cc, 14
    j    see_kw1
4:  addi xx, aa, -9
    bgez xx, 5f
    addi aa, aa, 13
    bltu bb, yy, see_kw         # ?BRANCH, BRANCH back: UNTIL, AGAIN
    addi aa, aa, -13
    j    see_kw                 # ?BRANCH forward: IF
5:  addi xx, aa, -10
    sltiu xx, xx, 2
    add  tos, tos, xx           # ELSE, REPEAT: they do the THEN that follows
    addi xx, aa, -12
    beqz xx, 6f                 # AFT
    addi xx, aa, -18
    bnez xx, see_kw             # FOR
6:  addi tos, tos, 256          # they do the BEGIN that follows
    j    see_kw
8:  lw   t1, 8(sp)              # the word itself: RECURSE
    addi t1, t1, -2
    bne  t1, bb, see_out
    li   aa, K_RECUR
see_kw:                         # print word number aa
    li   cc, 8
see_kw1:
    la   xx, see_kw_tab - 8
    slli aa, aa, 1
    add  xx, xx, aa
    lhu  bb, 0(xx)
see_out:                        # tos = for 0(sp), bb = x, cc = where to go on
    sw   tos, 0(sp)
    mv   tos, bb
    jal  ip, see_go             # ip = see_do
see_do:
    .byte t(PNAME), t(SEE1)                     #  0: a word
    .byte t(WNUM), t(SEE1)                      #  4: a number
    .byte t(TNAME), t(WID), t(SEE1)             #  8: a word of the compiler
    .byte t(TNAME), t(WID)                      # 14: ... and its string
    .byte t(COUNT), t(TYPEE)
    .byte t(DOLIT), l('"'), t(EMIT), t(SPACE)
    .byte t(SEE1)
    .balign 2
see_go:
    add  ip, ip, cc
    INEXT
see_end:                        # leave SEE: its three cells, the name, its caller
    lw   ip, 16(sp)
    addi sp, sp, 20
    INEXT

    # nstr ( n -- b u )
    # Convert a number to a string: signed if BASE is ten, else unsigned.
NSTR:
    INEST
    .byte t(BASE), t(AT), t(DOLIT), l(10), t(XORR), t(QBRAN), t(NSTR1)
    .byte t(BDIGS), t(DIGS), t(EDIGS), t(EXIT)
NSTR1:
    .byte t(STR), t(EXIT)

    # pname ( ca -- )
    # Print the name of a word and a blank; or "&$" and its address in hex,
    # when it has no name or typing the name would compile another word; on
    # the next line when this one has no room for it.
    # wid ( na -- )  wnum ( n -- )   the same for a name, for a number
PNAME:
    INEST
    .byte t(DUP), t(TOR), t(TNAME), t(QDUP), t(QBRAN), t(PNAM2)
    .byte t(NCOUNT)
    .byte t(DDUP), t(PACKN), t(NAMEQ), t(DROP)  # look the name up: ( b u ca' )
    .byte t(RAT), t(XORR), t(QBRAN), t(PNAM0)
    .byte t(DDROP)
PNAM2:                                          # no name, or one that a newer
    .byte t(RFROM), t(BASE), t(AT), t(TOR), t(HEX)      # word has: &$address
    .byte t(BDIGS), t(DIGS), t(DOLIT), l('$'), t(HOLD)
    .byte t(DOLIT), l(AMP_CHAR), t(HOLD), t(EDIGS)
    .byte t(RFROM), t(BASE), t(STORE), t(BRAN), t(PNAM1)
PNAM0:
    .byte t(RFROM), t(DROP)
PNAM1:                                          # ( b u )
    .byte t(DUP), t(ROOM), t(TYPEE), t(SPACE), t(EXIT)
WID:
    INEST
    .byte t(NCOUNT), t(BRAN), t(PNAM1)
WNUM:
    INEST
    .byte t(NSTR), t(BRAN), t(PNAM1)

    # vsize ( a -- n )
    # The size of the data word at a in the variable space: the distance
    # to the next higher address that a data word has, or to HERE.
VSIZE:
    lw   yy, RAMOFF(U_DP)(rambase)
    lw   xx, RAMOFF(U_CONTEXT)(rambase)
    jal  dict_cfa
1:  beqz xx, 4f
    lhu  bb, 0(aa)
    li   cc, 0x9282             # c.jalr x5: a constant or a data word
    bne  bb, cc, 3f
    lhu  bb, 2(aa)
    lhu  cc, 4(aa)
    slli cc, cc, 16
    or   bb, bb, cc
    bgeu tos, bb, 3f
    bgeu bb, yy, 3f
    mv   yy, bb
3:  jal  dict_next
    j    1b
4:  sub  tos, yy, tos
    INEXT

    # Steps for LIST and for the dumps of SEE              (return to t1)
    #   in:  bb = a name address
    #   out: yy = the name address of the word made after it, 0 if it is
    #        the newest                                 clobbers: aa xx ra
dict_newer:
    lw   xx, RAMOFF(U_CONTEXT)(rambase)
    li   yy, 0
1:  beq  xx, bb, 2f
    beqz xx, 2f
    mv   yy, xx
    jal  dict_next
    j    1b
2:  jr   t1

    # newer ( na -- na' | 0 )
    # The word made after the word na; 0 if na is the newest.
NEWER:
    mv   bb, tos
    jal  t1, dict_newer
    mv   tos, yy
    INEXT

    # wend ( na -- a )
    # Where the word na ends: where the next word begins (its link field),
    # or at CP; and for a word in flash, at the end of its block if that
    # comes first.  (If the next word is a table of ICREATE with a cell in
    # front of its header, for the alignment, that cell counts as part of
    # this word.)
WEND:
    mv   bb, tos
    jal  t1, dict_newer
    lw   tos, RAMOFF(U_CP)(rambase)
    beqz yy, 1f
    addi tos, yy, -2
1:  srli aa, bb, 29
    bnez aa, 3f                 # a word in RAM
    la   xx, FTOP
2:  jal  blk_next               # the end of this block:
    mv   xx, yy
    bgeu bb, yy, 2b             #   the word is behind it
    bgeu yy, tos, 3f
    mv   tos, yy
3:  INEXT

    # dumph ( a a' -- )
    # Print the 16-bit cells from a to a' as  number H,  each.
DUMPH:
    INEST
DUMPH1:
    .byte t(DDUP), t(ULESS), t(QBRAN), t(DUMPH2)
    .byte t(OVER), t(HAT), t(WNUM), t(DOLIT), t(HCOMMA), t(PNAME)
    .byte t(SWAP), t(TWOP), t(SWAP), t(BRAN), t(DUMPH1)
DUMPH2:
    .byte t(DDROP), t(EXIT)

    # SEE ( -- ; <name> )
    # Decompile a word.
    Head NOFLAGS, "SEE"
SEE:
    INEST
    .byte t(TICK), t(NL0), t(BRAN), t(SEEB+2)

    # (see) ( ca -- )
    # SEE for the word at ca, from where the cursor is.
SEEB:
    INEST
    .byte t(DUP), t(DOLIT), t(KEND), t(ULESS), t(QBRAN), t(SEE0)
    .byte t(DROP), t(DOTQP)                     # a word of the kernel
    .byte 6
    .ascii "kernel"
    .byte 0
    .byte t(EXIT)
SEE0:
    .byte t(DUP), t(TNAME), t(TOR)              # R: its name
    .byte t(DUP), t(HAT), t(DOLITU), l(0x9202), t(SUBB)
    .byte t(QDUP), t(QBRAN), t(SEE4)            # c.jalr x4
    .byte t(DOLIT), l(0x9282 - 0x9202), t(XORR), t(QBRAN), t(SEE2)
    .byte t(DOLIT), t(CODE), t(PNAME)           # machine code: all but the
    .byte t(RAT), t(WID)                        # last cell, which END-CODE made
    .byte t(RFROM), t(WEND), t(TWOM), t(DUMPH)
    .byte t(DOLIT), t(ENDCODE), t(PNAME)
    .byte t(EXIT)
SEE2:                                           # c.jalr x5 and a value
    .byte t(EXECU)
    .byte t(DUP), t(DOLIT32), ll(DPP), t(SUBB), t(DOLIT), l(VAR_SIZE), t(ULESS)
    .byte t(QBRAN), t(SEE5)
    .byte t(DUP), t(VSIZE)                      # in the variable space
    .byte t(DUP), t(DOLIT), l(4), t(XORR), t(QBRAN), t(SEE3)
    .byte t(DOLIT), t(CREAT), t(PNAME), t(RAT), t(WID)
    .byte t(WNUM), t(DOLIT), t(ALLOT), t(PNAME), t(BRAN), t(SEE3A)
SEE3:
    .byte t(DROP), t(DOLIT), t(VARIA), t(PNAME), t(RAT), t(WID)
SEE3A:
    .byte t(DOTQP)
    .byte 2
    .ascii "\\ "
    .byte 0
    .byte t(AT), t(WNUM)
    .byte t(RFROM), t(DROP)
    .byte t(EXIT)
SEE5:
    .byte t(WNUM), t(DOLIT), t(CONST), t(PNAME), t(RFROM), t(WID)
    .byte t(EXIT)
SEE4:                                           # a colon list
    .byte t(DUP), t(TWOP), t(HAT)               # what it begins with
    .byte t(DUP), t(DOLIT), t(DOMARK), t(XORR), t(QBRAN), t(SEE6)
    .byte t(DOLIT), t(DOVAR), t(XORR), t(QBRAN), t(SEE7)
    .byte t(DOLIT), t(COLON), t(PNAME), t(RAT), t(WID)
    .byte t(TWOP), t(DUP), t(TOR), t(TOR), t(DOLIT), l(-512), t(TOR)
    .byte t(SEE1)                               # (does not come back)
SEE6:                                           # a marker
    .byte t(DDROP), t(DOLIT), t(MARKER), t(PNAME), t(RFROM), t(WID)
    .byte t(EXIT)
SEE7:                                           # a table of ICREATE: its cells
    .byte t(DOLIT), t(ICREAT), t(PNAME), t(RAT), t(WID)
    .byte t(DOLIT), l(4), t(PLUS), t(RFROM), t(WEND), t(DUMPH)
    .byte t(EXIT)


    # LIST ( -- ; [<name>] )
    # List the words that are still in RAM, the oldest first, each as SEE
    # prints it: what is shown can be typed in again.  With a name: list
    # from that word (a marker, for example) to the newest, saved or not.
    # The listing stops when the screen is full, as that of WORDS does.
    Head NOFLAGS, "LIST"
LIST:
    INEST
    .byte t(TOKEN), t(DUP), t(CAT), t(QBRAN), t(LIST1)
    .byte t(NAMEQ), t(QDUP), t(QBRAN), t(LIST5)
    .byte t(SWAP), t(DROP), t(TWOM), t(AAT)     # the word before it
    .byte t(BRAN), t(LIST2)
LIST1:
    .byte t(DROP), t(FLAST), t(AT)              # the newest saved word
LIST2:
    .byte t(DOLIT), l(0), t(TEMP), t(STORE)     # (the lines, for NL)
    .byte t(DUP)                                # ( first-1 na )
LIST3:
    .byte t(NEWER), t(QDUP), t(QBRAN), t(LIST4)
    .byte t(LISTQ), t(QDUP), t(QBRAN), t(LIST3)
    .byte t(NL), t(SEEB)
    .byte t(BRAN), t(LIST3)
LIST4:
    .byte t(DROP), t(EXIT)
LIST5:
    .byte t(ERROR)

    # ( first-1 na -- first-1 na ca | first-1 na 0 )
    # What LIST shows for the word na: the word itself; for a word with a
    # slot the word that has the slot now - and nothing (0) if a word
    # further back in the listing has shown it already.
LISTQ:
    pushs
    mv   xx, tos
    jal  dict_cfa
    mv   tos, aa
    lbu  bb, 0(xx)
    andi bb, bb, SLOTT
    beqz bb, LISTQ4
    lh   cc, -2(aa)                     # the token of its slot
    lw   yy, 4(stack)
LISTQ1:
    jal  dict_next                      # the words before it, to the first
    beq  xx, yy, LISTQ3
    beqz xx, LISTQ3
    lbu  bb, 0(xx)
    andi bb, bb, SLOTT
    beqz bb, LISTQ1
    lh   bb, -2(aa)
    bne  bb, cc, LISTQ1
    li   tos, 0
    INEXT
LISTQ3:
    add  cc, cc, rambase
    lh   tos, -1(cc)
    bgez tos, LISTQ4
    add  tos, tos, rambase
LISTQ4:
    INEXT


###
###  Cold boot
###


    # HI ( -- )
    # Display the sign-on message of eForth.
    Head NOFLAGS, "HI"
HI:
    INEST
    .byte t(CR), t(DOTQP)
    .byte HI_MESSAGE2-HI_MESSAGE1
HI_MESSAGE1:
    .ascii WELCOME_MESSAGE
HI_MESSAGE2:
    .balign 2,0 
    .byte t(EXIT)


###
###  The dictionary in flash: SAVE EMPTY APP! MARKER
###
#
#  The flash from CTOP (the end of the kernel, a multiple of 64) to
#  Flash_end belongs to the user.  It begins with the name of the program:
#
#     CTOP-4   "RVF1", the last 4 bytes of the kernel
#     CTOP     the name: 1 to 16 characters ($21 .. $7E), the rest $FF;
#              all $FF: no name.  TITLE writes it.
#     CTOP+16  (FTOP) the first block
#
#  A programmer that reads the flash finds CTOP by the mark, and so the
#  name; the number of blocks that count is the version of the program
#  (every SAVE and APP! makes it one more).  tools/imageid.py does that
#  for an image file.
#
#  From FTOP on the flash holds a chain of blocks.  Each SAVE and each
#  APP! appends one, into erased flash, without erasing anything:
#
#     +0  next   address of the next block (= the end of this one)
#     +2  last   name address of the newest saved word
#     +4  dp     DP, the top of the variable space (low 16 bits)
#     +6  boot   code address of the turnkey word
#     +8  the saved words: the RAM dictionary as it was, relocated
#                (nothing, for APP!)
#
#  "next" is written last: a block counts when it is there.  It is a
#  multiple of 4, as is the start of the RAM dictionary, so words keep
#  their alignment when they move.  COLD walks the chain (FSCAN); the last
#  block has everything it needs to know.
#
#  A page that holds a block that counts is never erased: flash is taken
#  back in whole pages only, and nothing has to be kept in RAM meanwhile
#  (a power failure at any moment leaves all blocks before as they were).
#  For that there is the seal: a cell 0 where the "next" of a block would
#  be.  It says that the rest of this page is not used and that the chain
#  goes on at the next page.
#   - MARKER seals, unless the flash is used up to a page boundary: its
#     block then begins a page, and forgetting it is erasing pages.  (So
#     the block of a marker is never in the page of the name: a marker
#     that is the first thing saved gives up the 48 bytes behind the name.)
#   - If a SAVE was cut short by a reset or a power failure, flash behind
#     the last block is not blank.  COLD then cleans up (TRIM): it erases
#     the pages behind the one where the last block ends and, if that one
#     has something of the cut SAVE too, seals it.


    # fscan ( -- )
    # Walk the blocks in flash.  Sets FCP, FLAST, FDP and 'BOOT.
    # Head NOFLAGS, "FSCAN"
FSCAN:
    la   xx, FTOP                       # the first block
    la   aa, KLAST                      # the state without any block
    addi bb, rambase, RAMOFF(DPP)
    la   cc, HI
FSCAN1:
    jal  blk_next                       # the next block:
    bgeu xx, yy, FSCAN2                 #   must be further up,
    li   t1, Flash_end
    bltu t1, yy, FSCAN2                 #   inside the flash (0xFFFF is not),
    andi t1, yy, 3
    bnez t1, FSCAN2                     #   and aligned
    lhu  t1, 0(xx)
    beqz t1, FSCAN3                     # a seal: nothing else is in it
    lhu  aa, 2(xx)
    lhu  bb, 4(xx)
    add  bb, bb, rambase
    addi bb, bb, RAM_start - RAM_end
    lhu  cc, 6(xx)
FSCAN3:
    mv   xx, yy
    j    FSCAN1
FSCAN2:
    sw   xx, RAMOFF(U_FCP)(rambase)
    sw   aa, RAMOFF(U_FLAST)(rambase)
    sw   bb, RAMOFF(U_FDP)(rambase)
    sw   cc, RAMOFF(U_BOOT)(rambase)
    INEXT

    # A step along the chain.                           (return to ra)
    # in: xx = a block;  out: yy = the block behind it: its "next", or
    # for a seal the next page
blk_next:
    lhu  yy, 0(xx)
    bnez yy, 1f
    ori  yy, xx, 63
    addi yy, yy, 1
1:  ret

    # ( a -- a' )  the block behind the block a
BNEXT:
    mv   xx, tos
    jal  blk_next
    mv   tos, yy
    INEXT


    # trim ( a -- )
    # Make the flash from a to its end blank again, if it is not: erase
    # the pages from the first page boundary at or behind a that are not
    # blank.  If a is inside a page and that page is not blank from a on,
    # it gets a seal at a: the next block will begin with the next page.
    # (The pages first, the lowest one first: at no moment does the chain
    # lead into something that is not a block.  Most times there is
    # nothing to do, and the screen is off for less than a millisecond.)
    # Head NOFLAGS, "TRIM"
TRIM:
    INEST
    .byte t(VOFF), t(TOR)
    .byte t(DUP), t(DOLIT), l(63), t(PLUS), t(DOLIT), l(-64), t(ANDD)
    .byte t(DUP)                                # ( a page page )
TRIM2:
    .byte t(DUP), t(DOLIT), l(Flash_end), t(XORR), t(QBRAN), t(TRIM4)
    .byte t(DUP), t(DOLIT), l(64), t(PBLANK), t(INVER), t(QBRAN), t(TRIM3)
    .byte t(DUP), t(IERASE)
TRIM3:
    .byte t(DOLIT), l(64), t(PLUS), t(BRAN), t(TRIM2)
TRIM4:
    .byte t(DROP), t(OVER), t(SUBB)             # ( a n ) what is left of a's page
    .byte t(OVER), t(SWAP), t(PBLANK), t(INVER), t(QBRAN), t(TRIM5)
    .byte t(DOLIT), l(0), t(OVER), t(ISTORE)    # the seal
TRIM5:
    .byte t(DROP), t(RFROM), t(VREST)
    .byte t(EXIT)


    # EMPTY ( -- )
    # Forget all words that have not been saved, and the variable space
    # they took.  Flash is not touched.
    Head NOFLAGS, "EMPTY"
EMPTY:
    INEST
    .byte t(FLAST), t(AT), t(DUP), t(LAST), t(STORE), t(CNTXT), t(STORE)
    .byte t(FDP), t(AT), t(DP), t(STORE)
    .byte t(RDICT0), t(CPSTO)
    .byte t(REBUILD)
    .byte t(EXIT)


    # ?room ( n -- )
    # Abort unless a block with n bytes of words fits into the flash.
    # Head NOFLAGS, "?ROOM"
QROOM:
    INEST
    .byte t(FCP), t(AT), t(PLUS)
    .byte t(DOLIT), l(Flash_end-8), t(SWAP), t(ULESS), t(ABORQ)
    .byte 11
    .ascii " flash full"
    .byte t(EXIT)


    # block ( n -- )
    # Write the header of a block with n bytes of words, which makes the
    # block valid, and move on to the place of the next one.
    # Head NOFLAGS, "BLOCK"
BLOCK:
    INEST
    .byte t(FCP), t(AT), t(TOR)
    .byte t(FLAST), t(AT), t(RAT), t(TWOP), t(ISTORE)
    .byte t(FDP),   t(AT), t(RAT), t(DOLIT), l(4), t(PLUS), t(ISTORE)
    .byte t(TBOOT), t(AT), t(RAT), t(DOLIT), l(6), t(PLUS), t(ISTORE)
    .byte t(RAT), t(PLUS), t(DOLIT), l(8), t(PLUS)
    .byte t(DUP), t(RFROM), t(ISTORE)           # "next": the block is there
    .byte t(FCP), t(STORE)
    .byte t(EXIT)


    # (save) ( a -- f )
    # Program the RAM dictionary, RDICT .. CP, into the flash at a.  Cells
    # marked in the relocation map get the distance added.  Everything is
    # read back; f is zero if it is as it should be.
    # Head NOFLAGS, "(SAVE)"
PSAVE:
    push ip
    li   ip, 0                          # collects the differences
    addi xx, rambase, RAMOFF(RDICT)     # source
PSAVE1:
    lw   yy, RAMOFF(U_CP)(rambase)
    bgeu xx, yy, PSAVE3
    jal  mapaddr
    lbu  bb, RAMOFF(RMAP)(aa)
    and  bb, bb, cc
    lhu  aa, 0(xx)
    beqz bb, PSAVE2
    # a reference into the RAM dictionary: (address - RAM_end).  The
    # place it will have in flash is (address - xx + tos).
    add  aa, aa, rambase
    sub  aa, aa, xx
    add  aa, aa, tos
PSAVE2:
    mv   yy, tos
    jal  flash_prog16                   # leaves aa as 16 bit
    lhu  bb, 0(tos)
    xor  bb, bb, aa
    or   ip, ip, bb
    addi tos, tos, 2
    addi xx, xx, 2
    j    PSAVE1
PSAVE3:
    mv   tos, ip
    pop  ip
    INEXT


    # SAVE ( -- )
    # Move all new words from RAM to flash, as one block.  They run from
    # flash afterwards, and the RAM dictionary is empty again.
    Head NOFLAGS, "SAVE"
SAVE:
    INEST
    .byte t(LAST), t(AT), t(CNTXT), t(AT), t(XORR), t(ABORQ)
    .byte 13
    .ascii " compile only"            # not inside a definition
    .byte t(CP), t(AT), t(RDICT0), t(SUBB), t(ALIGNED)
    .byte t(DUP), t(QBRAN), t(SAVE2)            # nothing there
    .byte t(DUP), t(QROOM)
    .byte t(VOFF), t(TOR)                       # a clean black screen meanwhile
    .byte t(FCP), t(AT), t(DOLIT), l(8), t(PLUS), t(DUP), t(PSAVE)
    .byte t(QBRAN), t(SAVE1)
    .byte t(RFROM), t(VREST)
    .byte t(TRUE), t(ABORQ)
    .byte 12
    .ascii " flash error"
    .byte 0
SAVE1:
    .byte t(LAST), t(AT), t(RDICT0), t(SUBB), t(PLUS), t(FLAST), t(STORE)
    .byte t(HERE), t(FDP), t(STORE)
    .byte t(BLOCK)
    .byte t(RFROM), t(VREST)
    .byte t(EMPTY)
    .byte t(EXIT)
SAVE2:
    .byte t(INVER), t(ABORQ)
    .byte 16
    .ascii " nothing to save"
    .byte 0
    # never reached


    # APP! ( ca -- )    Turnkey
    # Make the word at ca the one that COLD starts.  It must be in flash
    # (saved).  Esc, typed within a second after a reset, skips it.
    #    ' HI APP!   is the factory setting.
    Head NOFLAGS, "APP!"
APPST:
    INEST
    .byte t(DUP), t(DOLIT), l(29), t(RSHIFT), t(ABORQ)
    .byte 11
    .ascii " save first"
    .byte t(DOLIT), l(0), t(QROOM)
    .byte t(TBOOT), t(STORE)
    .byte t(VOFF)
    .byte t(DOLIT), l(0), t(BLOCK)
    .byte t(VREST)
    .byte t(EXIT)


    # MARKER ( -- ; <string> )
    # Make a word that, when executed, forgets itself and all words made
    # after it, saved or not, and the variable space they took.  A marker
    # must be the first new word after a SAVE (or EMPTY), so that it is the
    # first word of a block: forgetting takes whole blocks out of the flash.
    # The block will begin a page: if the flash is not used up to a page
    # boundary, the rest of the page is given up (a seal).
    Head NOFLAGS, "MARKER"
MARKER:
    INEST
    .byte t(CP), t(AT), t(RDICT0), t(XORR), t(ABORQ)
    .byte 11
    .ascii " save first"
    .byte t(FCP), t(AT), t(DUP), t(DOLIT), l(63), t(ANDD), t(QBRAN), t(MARK1)
    .byte t(VOFF), t(DOLIT), l(0), t(ROT), t(ISTORE), t(VREST)
    .byte t(FSCAN), t(DUP)
MARK1:
    .byte t(DROP)
    .byte t(TOKEN), t(SNAME)
    .byte t(DOLIT), l(0x9202), t(HCOMMA)  # opcode of c.jalr x4 (call INEST)
    .byte t(DOLIT), t(DOMARK), t(HCOMMA)
    .byte t(OVERT)
    .byte t(EXIT)

    # run time routine of a marker
DOMARK:
    INEST
    .byte t(RFROM)                              # an address inside the marker
    .byte t(EMPTY)
    .byte t(DUP), t(DOLIT), l(29), t(RSHIFT), t(QBRAN), t(DOMARK1)
    .byte t(DROP), t(EXIT)                      # it was in RAM: that was all
DOMARK1:
    .byte t(TOR), t(DOLIT), t(FTOP)             # find its block
DOMARK2:
    .byte t(DUP), t(BNEXT), t(DUP), t(RAT), t(GREAT), t(QBRAN), t(DOMARK3)
    .byte t(RFROM), t(DDROP)
    .byte t(TRIM)                               # take it out, with all after it
    .byte t(FSCAN), t(EMPTY)                    # see what is left
    .byte t(DOTOK), t(QUIT)                     # (the caller may be gone)
DOMARK3:
    .byte t(SWAP), t(DROP), t(BRAN), t(DOMARK2)


    # TITLE ( -- ; <string> )
    # Give the program in flash its name: the next word of the input, cut
    # to 16 characters, is written into the name field at CTOP.  That can
    # be done once: if there is a name, TITLE shows it and writes nothing
    # (only FACTORY-RESET takes a name away).  Without a word behind it,
    # and without a name in flash, TITLE does nothing.
    # (The name is laid out at an aligned place above HERE, with $FF
    # around it, and written as 8 cells; I! skips those that stay $FFFF.
    # Shown are all 16 bytes of the field: EMIT ignores $FF, as long as
    # the drivers have the graphics characters, TERM_GFX.)
    Head NOFLAGS, "TITLE"
TITLE:
    INEST
    .byte t(DOLIT), t(CTOP), t(DUP), t(AT), t(ONEP), t(QBRAN), t(TITLE2)
    .byte t(SPACE), t(DOLIT), l(NAME_LEN-1), t(TOR)   # there is one: show it
TITLE1:
    .byte t(COUNT), t(EMIT), t(DONXT), t(TITLE1)
    .byte t(ABORQ)
    .byte 7
    .ascii " is set"
TITLE2:
    .byte t(BLANK), t(PARSE), t(DOLIT), l(NAME_LEN), t(MIN)   # ( ctop b u )
    .byte t(HERE), t(ALIGNED), t(DUP), t(TOR)
    .byte t(DOLIT), l(NAME_LEN), t(TRUE), t(FILL)
    .byte t(RAT), t(SWAP), t(CMOVE)                   # ( ctop )
    .byte t(VOFF), t(SWAP), t(RFROM), t(SWAP)         # ( f a ctop )
    .byte t(DOLIT), l(NAME_LEN), t(IWRITE), t(VREST)
    .byte t(EXIT)


###
###  -- wost tools ----------------------------------------------------
###

    # ms ( n -- )
    # burn n milliseconds
    Head NOFLAGS, "MS"
MILLIS:
    li   xx, STK_BASEADDR
    beqz tos, MILLIS3
    lw   bb, STK_CNTL(xx)
MILLIS1:
    # bb = time of the end of this millisecond.  (Counted on from the end
    # of the last one, not from the moment the loop noticed it: with the
    # screen on that is up to a scan line later, about 2 % in the long run.)
    li   aa, one_millisec
    add  bb, bb, aa
    # while  SysTick->CNT - bb  < 0
MILLIS2:
    lw   aa, STK_CNTL(xx)
    sub  aa, aa, bb
    bltz aa, MILLIS2
    addi tos, tos, -1
    bnez tos, MILLIS1
MILLIS3:
    pops
    INEXT


#if SND_BEEP
    # beep ( hz ms -- )
    # A tone on the buzzer.  Returns at once; the tone ends by itself.  A
    # new BEEP cuts off the one that is on; 0 hz or 0 ms is silence.  The
    # work is done by the drivers (snd.S): hz 12 and up (less is silence),
    # the pitch is right to 2/3 us of the half period; ms up to 357000.
    Head NOFLAGS, "BEEP"
BEEP:
    INEST
    .byte t(DOLIT), l(SND_MS), t(STAR)                      # length in ticks
    .byte t(SWAP), t(DOLIT32), ll(SND_HALF_HZ), t(SWAP), t(SLASH)
    .byte t(BEEP1)

    # ( ticks half-period -- )  and EXIT
BEEP1:
    mv   a0, tos
    lw   a1, 0(stack)
    lw   tos, 4(stack)
    addi stack, stack, 8
    jal  beep_start         # uses a0..a5
    pop  ip
    INEXT
#endif


    # RND ( n -- u )
    # A random number, 0 <= u < n (n unsigned; 0 RND gives all 32 bits).
    # Needs no seed: every call mixes the SysTick counter into the state,
    # so the numbers depend on the moment of each call, and with that on
    # the timing of the key presses.
    Head NOFLAGS, "RND"
RND:
    INEST
    .byte t(RAND), t(UMOD), t(DROP)     # (U/MOD by 0: all is remainder)
    .byte t(EXIT)

    # ( n -- u n )  u: 32 random bits, the xorshift (13, 17, 5) of the
    # state and the counter.  A state of 0 would stay 0; it is 0 after
    # reset, and could become 0 when the counter is mixed in.
RAND:
    li   xx, STK_BASEADDR
    lw   aa, STK_CNTL(xx)
    lw   bb, RAMOFF(U_RND)(rambase)
    xor  bb, bb, aa
    bnez bb, RAND1
    mv   bb, rambase        # (any number but 0)
RAND1:
    slli aa, bb, 13
    xor  bb, bb, aa
    srli aa, bb, 17
    xor  bb, bb, aa
    slli aa, bb, 5
    xor  bb, bb, aa
    sw   bb, RAMOFF(U_RND)(rambase)
    addi stack, stack, -4
    sw   bb, 0(stack)
    INEXT


    # c,accu ( -- a-addr )
    # A variable for collectiting bytes
    # Only for core internal use, so header is commented out
    # Head NOFLAGS, "C,ACCU"
C_COMMA_ACCU:
    ICONST
    .4byte C_COMMA_ACCU_ADDR


    # c,init ( -- )
    # initialize the c, structure
    Head NOFLAGS, "C,INIT"
C_COMMA_INIT:
    INEST
    .byte t(DOLIT),l(0),t(C_COMMA_ACCU),t(STORE)
    .byte t(EXIT)

    # : c,init  ( -- )  \ initialize the c, structure
    #    0 c,accu !  ;


    # c, ( c -- )
    # emulate c, with h,
    Head NOFLAGS, "C,"
C_COMMA:
    INEST
    .byte t(C_COMMA_ACCU),t(AT),t(QDUP),t(QBRAN),t(C_COMMA1)
    .byte t(DOLIT),l(0xff),t(ANDD),t(SWAP)
    .byte t(DOLIT),l(8),t(LSHIFT),t(ORR),t(HCOMMA)
    .byte t(C_COMMA_INIT)
    .byte t(EXIT)
C_COMMA1:
    .byte t(DOLIT),l(0x100),t(ORR),t(C_COMMA_ACCU),t(STORE)
    .byte t(EXIT)

    # : c,  ( c -- )  \ emulate c, with h,
    #    c,accu @ ?DUP IF
    #       $FF AND SWAP  8 lshift  OR h,
    #       c,init
    #    ELSE
    #       $0100 OR c,accu !
    #    THEN ;


    # c,flush ( -- )
    # must be called a the end of a c, sequence
    # takes care of writing an eventually existing orphan byte
    Head NOFLAGS, "C,FLUSH"
C_FLUSH:
    INEST
    .byte t(C_COMMA_ACCU),t(AT),t(QBRAN),t(C_FLUSH1)
    .byte t(DOLIT),l(0),t(C_COMMA)
C_FLUSH1:
    .byte t(EXIT)

    # : c,flush  ( -- )  \ must be called to flush after
    #                    \ odd number of c, calls
    #    c,accu @ IF  0 c,  THEN  ;


    # bic ( x1 x2 -- x1&~x2 )
    # clear bits in x1 (NOS) selected by mask in x2 (TOS)
    # all bit positions in TOS that are '1' are cleared to '0' in the result
    Head NOFLAGS, "BIC"
BITCLEAR:
    lw   aa, 0(stack)
    addi stack, stack, 4
    xori tos, tos, -1     # not
    and  tos, tos, aa     # and
    INEXT


    # bis ( x1 x2 -- x1|x2 )
    # an alias for a bitwise OR 
    # all bit positions in TOS that are '1' are set to '1' in the result
    Head NOFLAGS, "BIS"
BITSET:
    #   j ORR   # could save a couple of bytes (4 to be precise)
    
    lw   aa, 0(stack)
    addi stack, stack, 4
    or   tos, tos, aa
    INEXT


    # bit ( x1 x2 -- f )
    # test bits in x1 (NOS) by using mask in x2 (TOS). If any positions 
    # in NOS that are '1' in TOS are also '1' then the result is 
    # true (-1), else false (0)
    Head NOFLAGS, "BIT"
BITTEST:
    lw   aa, 0(stack)
    addi stack, stack, 4
    and  tos, tos, aa
    sltiu tos, tos, 1
    addi tos, tos, -1
    INEXT


    # cell+ ( addr -- addr+4 )
    # Add 4 (cell size) to address
    Head NOFLAGS, "CELL+"
CELLP:    
    addi tos, tos, 4
    INEXT


    # cells ( n -- n*4 )
    # Multiply tos by 4
    Head NOFLAGS, "CELLS"
CELLS:    
    slli tos, tos, 2   # tos = tos * 4
    INEXT


    # true ( -- T )
    # put a true flag on the data stack
    Head NOFLAGS, "TRUE"
TRUE:
    ICONST
    .4byte -1


    # false ( -- F )
    # put a false flag on the data stack
    Head NOFLAGS, "FALSE"
FALSE:
    ICONST
    .4byte 0


    # factory-reset ( -- )
    # restore eForth to its delivery state: erase all saved words, the
    # name of the program and the user's characters (only the flash pages
    # that are not blank) and start again.
    # (TRIM goes through all pages from UGLYPH on.  Those between the
    # user's characters and CTOP are the kernel's: IERASE refuses them.)
    Head NOFLAGS, "FACTORY-RESET"
FACTORYRESET:
    INEST
#if TERM_GFX
    .byte t(DOLIT), t(UGLYPH), t(TRIM)
#else
    .byte t(DOLIT), t(CTOP), t(TRIM)
#endif
    .byte t(SOFTRESET)
    # this point is never reached

    # reset ( -- )
    # do a software reset
    Head NOFLAGS, "RESET"
SOFTRESET:
    INEST
    .byte t(CR)
    .byte t(DOLIT32),ll(0xbeef0080)  # KEY3 ($beef0000) + RESETSYS bit ($80)
    .byte t(DOLIT32),ll(0xe000e048)  # PFIC_CFGR (PFIC Interrupt Config Reg)
    .byte t(STORE)
    # this point is never reached


###
###  More arithmetic
###


    # /MOD ( n1 n2 -- rem quot )
    # Signed divide.  The quotient is rounded towards zero, the remainder
    # has the sign of n1 (as in C).
    Head NOFLAGS, "/MOD"
SLMOD:
    INEST
    .byte t(DDUP), t(XORR), t(TOR), t(OVER), t(TOR)
    .byte t(ABSS), t(SWAP), t(ABSS), t(SWAP), t(UMOD)
    .byte t(SWAP), t(RFROM), t(ZLESS), t(QBRAN), t(SLMOD1)
    .byte t(NEGAT)
SLMOD1:
    .byte t(SWAP), t(RFROM), t(ZLESS), t(QBRAN), t(SLMOD2)
    .byte t(NEGAT)
SLMOD2:
    .byte t(EXIT)


    # / ( n1 n2 -- quot )
    Head NOFLAGS, "/"
SLASH:
    INEST
    .byte t(SLMOD), t(SWAP), t(DROP)
    .byte t(EXIT)


###
###  The character shapes
###
#
#  The table of the drivers (../term: font.inc, gfx.inc), 8 bytes for each
#  character code from 32 on.  It stands here, and not with the drivers,
#  because its last 128 bytes, the 16 characters of the user (UGLYPH), are
#  written by GLYPH!: they must be two flash pages of their own.  The 112
#  characters before them are 14 pages, so the table begins a page.  The
#  kernel has to be padded to a page somewhere; here that costs nothing
#  more.  What follows the table is exactly the two pages that end with
#  the mark at CTOP: the last two words of the kernel.

KFONT:
    .skip (-(KFONT - address0)) & 63, 0xff
font:
    .include "font.inc"         # codes 0x20..0x7F
#if TERM_GFX
    .include "gfx.inc"          # codes 0x80..0x9F: must follow font.inc
#endif
font_end:


    # MOD ( n1 n2 -- rem )
    Head NOFLAGS, "MOD"
MODD:
    INEST
    .byte t(SLMOD), t(DROP)
    .byte t(EXIT)


###
###  ------------------------------------------------------------------
###

    # COLD ( -- )
    # The hilevel cold start sequence.
    Head NOFLAGS, "COLD"
COLD:
    INEST

    # clear user area, input buffer, RAM dictionary with its relocation
    # map, and variable space
    .byte t(TBOOT), t(DOLIT), l(VTOP-UPP), t(DOLIT), l(0), t(FILL)

    # initialize user area
    .byte t(DECIM), t(LBRAC)

    # find the saved words; clean up if a SAVE did not get to its end
    .byte t(FSCAN), t(FCP), t(AT), t(TRIM)
    .byte t(FSCAN)                      # (a seal moves FCP)
    .byte t(EMPTY)

    # start turnkey application or print welcome message.
    # An application gets a moment in which Esc keeps it from starting.
    .byte t(TBOOT), t(AT), t(DOLIT), t(HI), t(XORR), t(QBRAN), t(COLD3)
    .byte t(DOLIT), l(TURNKEY_MS/10), t(TOR)
COLD1:
    .byte t(DOLIT), l(10), t(MILLIS)
    .byte t(QKEY), t(QBRAN), t(COLD2)
    .byte t(DOLIT), l(27), t(EQUAL), t(QBRAN), t(COLD2)
    .byte t(RFROM), t(DROP), t(HI), t(BRAN), t(COLD4)
COLD2:
    .byte t(DONXT), t(COLD1)
COLD3:                          # (in the version that is the current one)
    .byte t(TBOOT), t(AT), t(DUP), t(TNAME), t(CURRENT), t(EXECU)
COLD4:
    .byte t(CR)

    # start interpretation
    .byte t(QUIT)

    # name address of the last word of the kernel
    .equ KLAST, 9b

KEND:                    # (for the size reports: the end before the padding)
    # The kernel ends at a page boundary, and its last 4 bytes are the
    # mark "RVF1": by it a programmer finds CTOP in a flash image, and
    # with it the name and the saved words (see "The dictionary in flash").
    .skip (60 - (KEND - address0)) & 63, 0xff
    .ascii "RVF1"
CTOP:   # End of the kernel.  Must be 64-aligned
