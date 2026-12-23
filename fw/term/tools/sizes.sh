#!/bin/sh
# sizes.sh - size report for the RVPC terminal firmware
#
# usage: sizes.sh <nm program> <size program> <file.elf> <title>
#
# Flash use per module comes from the boundary symbols _m<n>_<name> that
# main.S puts between the modules (everything is one .text section, so
# "size" alone cannot tell the modules apart).  RAM use is the driver RAM
# block defined in rvpc.inc; the program has no .data or .bss.
#
# GPL-3.0-only, see main.S.

set -eu
NM=$1
SIZE=$2
ELF=$3
TITLE=$4

sym() {     # value of a symbol, in decimal
    v=$("$NM" "$ELF" | awk -v s="$1" '$3 == s { print $1 }')
    [ -n "$v" ] || { echo "sizes.sh: symbol $1 not found" >&2; exit 1; }
    echo $((0x$v))
}

echo "== $TITLE =="
echo "flash, bytes per module:"
prev_name=
prev_addr=0
"$NM" -n "$ELF" | awk '$3 ~ /^_m[0-9]_/ { print $1, $3 }' | {
    while read -r addr name; do
        a=$((0x$addr))
        if [ -n "$prev_name" ]; then
            printf '  %-10s %5d\n' "${prev_name#_m?_}" $((a - prev_addr))
        fi
        prev_name=$name
        prev_addr=$a
    done
}
font=$(sym font)
font_end=$(sym font_end)
image_end=$(sym image_end)
demo=$(sym _m5_demo)
pix=$(( $(sym vid_pixels_end) - $(sym vid_pixels) ))
echo "  ---------------"
printf '  %-10s %5d   (startup + video + keyboard + terminal, no font)\n' drivers "$font"
printf '  %-10s %5d   (of the drivers: the pixel output code alone)\n' "  pixels" "$pix"
printf '  %-10s %5d\n' font $((font_end - font))
printf '  %-10s %5d\n' demo $((image_end - demo))
printf '  %-10s %5d   of 16384\n' image "$image_end"
echo "RAM, bytes:"
ram=$(sym DRV_RAM_SIZE)
ram_end=$(sym DRV_RAM_END)
printf '  %-10s %5d   0x%08X..0x%08X, %d of 2048 left\n' drivers "$ram" \
    "$(sym DRV_RAM_BASE)" "$ram_end" $((2048 - ram))
echo "sections (size -A):"
"$SIZE" -A "$ELF" | awk '$1 ~ /^\.(text|data|bss)$/ { printf "  %-10s %5d   at 0x%08X\n", $1, $2, $3 }'
