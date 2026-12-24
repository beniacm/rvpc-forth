/*
 * link.ld - memory map of the CH32V003 for RVPC eForth
 *
 * Flash is 16 KB at address 0 (programmed through its alias 0x08000000),
 * RAM is 2 KB at 0x20000000.  The program has no .data and no .bss: all
 * RAM locations are fixed addresses (rvpc.inc of the drivers, forth.S).
 * One LOAD segment, VMA = LMA, so that gdb can load the .elf at address 0.
 *
 * GPL-3.0-only, see main.S.
 */

OUTPUT_ARCH(riscv)
ENTRY(vectors)

MEMORY
{
    flash (rx) : ORIGIN = 0x00000000, LENGTH = 0x4000
    ram   (rw) : ORIGIN = 0x20000000, LENGTH = 0x0800
}

SECTIONS
{
    .text :
    {
        *(.text*)
        *(.rodata*)
    } > flash

    .data : { *(.data*) *(.sdata*) } > ram
    .bss  : { *(.bss*) *(.sbss*) *(COMMON) } > ram

    ASSERT(SIZEOF(.data) == 0 && SIZEOF(.bss) == 0,
           "no .data/.bss expected: RAM is laid out in rvpc.inc and forth.S")
    ASSERT(vectors == 0, "the vector table must be at address 0")
    ASSERT((vid_line_isr & 3) == 0 && (vid_pixels & 3) == 0,
           "the pixel code must start on a 4-byte boundary")
    ASSERT(vid_sled < 0x800, "vid_sled must be below 0x800 (jalr with a 12-bit address)")
    ASSERT((DRV_RAM_BASE & 0xFF) == 0, "DRV_RAM_BASE must be a multiple of 256")
    ASSERT(image_end == CTOP && (CTOP & 63) == 0,
           "the kernel must end on a flash page boundary")
    ASSERT((font & 63) == 0,
           "the character shapes must begin a flash page (GLYPH! rewrites their last two pages)")
    ASSERT(CTOP - font_end == GTAIL,
           "GTAIL in forth.S is not the number of bytes from the character shapes to CTOP")
    ASSERT(CTOP <= 0x3800, "less than 2 KB of flash left for saved words")
}
