#!/bin/sh
# sizes.sh - size report for RVPC eForth
#
# usage: sizes.sh <nm program> <file.elf> <title>
#
# Everything is one .text section, so the flash use per part comes from the
# boundary symbols _m<n>_<name> of main.S; the RAM layout comes from the
# symbols of rvpc.inc and forth.S.  The program has no .data or .bss.
#
# GPL-3.0-only, see main.S.

set -eu
NM=$1
ELF=$2
TITLE=$3

SYMS=$("$NM" "$ELF")
sym() {     # value of a symbol, in decimal
    v=$(printf '%s\n' "$SYMS" | awk -v s="$1" '$3 == s { print $1; exit }')
    [ -n "$v" ] || { echo "sizes.sh: symbol $1 not found" >&2; exit 1; }
    echo $((0x$v))
}
row() {     # row NAME START END
    printf '  0x%08X  %5d  %s\n' "$2" $(($3 - $2)) "$1"
}

font=$(sym font); font_end=$(sym font_end); forth=$(sym _m5_forth)
ctop=$(sym CTOP); fend=$(sym Flash_end); ftop=$((ctop + $(sym NAME_LEN)))
echo "== RVPC eForth, $TITLE =="
echo "flash:"
row "drivers: vectors, startup, video, keyboard, terminal" 0 "$forth"
row "Forth kernel, padded to a 64-byte page" "$forth" "$font"
row "character shapes; the last 128 bytes are the user's (GLYPH!)" "$font" "$font_end"
row "Forth kernel, its last words (to CTOP)" "$font_end" "$ctop"
printf '              %5d  Forth kernel in all, %d of it padding\n' \
    $((font - forth + ctop - font_end)) $((font - $(sym KFONT) + ctop - 4 - $(sym KEND)))
row "name of the program (TITLE)" "$ctop" "$ftop"
row "free for saved words (to the end of the flash)" "$ftop" "$fend"
printf '  kernel image %d bytes of %d; a block of saved words has 8 bytes of header\n' "$ctop" "$fend"
words=$(printf '%s\n' "$SYMS" | grep -c ' Name_[0-9]*$' || true)
printf '  words with a name in the kernel: %d\n' $((words + 1))

r0=$(sym DRV_RAM_BASE); upp=$(sym UPP); tib=$(sym TIBB); rd=$(sym RDICT)
map=$(sym RMAP); dpp=$(sym DPP); vtop=$(sym VTOP); spp=$(sym SPP); rpp=$(sym RPP)
echo "RAM:"
row "driver block (line buffers, keyboard ring, screen)" "$r0" "$upp"
row "user area" "$upp" "$tib"
row "terminal input buffer" "$tib" "$rd"
row "RAM dictionary (new words until SAVE) and call table" "$rd" "$map"
row "relocation map (1 bit per 16-bit cell)" "$map" "$dpp"
row "variable space ($(sym PAD_GAP) of it scratch above HERE)" "$dpp" "$vtop"
row "data stack ($(( (spp - vtop) / 4 )) cells)" "$vtop" "$spp"
row "return stack (2 x 48 interrupt frames + $(( (rpp - spp - 96) / 4 )) cells)" "$spp" "$rpp"
