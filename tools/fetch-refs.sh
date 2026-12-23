#!/bin/sh
# fetch-refs.sh - get the two upstream projects this work is based on into
# refs/, at the commits it was developed against.  They are needed only for
#   - the simulator's oracle tests        (make -C emu test)
#   - the benchmark against stock eForth  (make -C fw/forth bench, make test)
#   - regenerating the font               (fw/term/tools/mkfont.py)
# Building and flashing the Forth needs none of them.
set -eu
cd "$(dirname "$0")/.."
mkdir -p refs

get() {   # get <dir> <url> <commit>
    if [ ! -d "refs/$1/.git" ]; then
        git clone "$2" "refs/$1"
    fi
    git -C "refs/$1" checkout --quiet "$3" || {
        git -C "refs/$1" fetch --quiet origin
        git -C "refs/$1" checkout --quiet "$3"
    }
    echo "refs/$1 at $3"
}

get RVPC        https://github.com/OLIMEX/RVPC.git         2b9675ba39c29370eafcc6df597609a9d5ea3297
get RV003eForth https://codeberg.org/wost/RV003eForth.git  86b40cf6b9f8729cbbe4ae73017aa5c7fe32cfa7
