\ cave.fth - a bat flies through a cave
\ for RVPC eForth, 31-column build.  GPL-3.0-only.
\
\ Type the lines in as they are (not the ones that begin
\ with a backslash).  SAVE moves what you typed so far to
\ flash and empties the RAM dictionary for the next part.
\ Start the game with CAVE.  NOCAVE removes it again.
\
\ Needs gamekit.fth: type that in first.
\
\ A game for one, with one key.  The bat falls all the
\ time.  Space, W or the cursor key up makes it flap its
\ wings once, and that lifts it a little more than a row.
\ The cave comes from the right, and with it columns of
\ rock that have a gap.  Every column that the bat gets
\ past is a point.  When the bat touches rock, the roof
\ or the floor, the flight is over: then any key starts
\ a new one, and Esc ends the game.  Esc ends it during a
\ flight too.  The top row shows the points of this flight
\ and the best flight since power-on.
\
\ This file is also the example for characters of your
\ own: all 16 of them, 144..159, are used.  (There are
\ only these 16: a game that is typed in after this one
\ gives them its own shapes, as this one does to the
\ shapes of a game before it.)
\
\ The bat is a picture of 8 x 6 pixels, drawn twice: with
\ the wings up and with the wings down.  A character cell
\ is 8 pixels high, so the bat could only move in steps
\ of 8 pixels if it had one character.  It has six for
\ each picture, with the bat 0, 2, 4 and 6 pixels below
\ the top of the cell; for 4 and 6 pixels it does not fit
\ into the cell any more, and a second character shows
\ the rest in the cell below.  So it moves in steps of 2
\ pixels, a quarter of a row:
\
\   wings  wings   the bat is so far below the top of
\   up     down    its cell
\   144    150     0 pixels
\   145    151     2 pixels
\   146    152     4 pixels: the part in its cell
\   147    153     6 pixels: the part in its cell
\   148    154     4 pixels: the part in the cell below
\   149    155     6 pixels: the part in the cell below
\
\   156  157   the end of rock that hangs from the roof,
\              its left and its right half
\   158  159   the end of rock that stands on the floor,
\              its left and its right half
\
\ The rest of the rock is the full block, 143.  The edge
\ of the roof is one of 131, 135, 139 and 143 (the upper
\ half of a cell and none, one or both of the quarters
\ below it), the edge of the floor one of 140..143.
\
\ The screen is 31 columns (x 0..30) by 18 rows (y 0..17).
\ Row 0 has the points.  Row 1 is the roof and row 17 the
\ floor; the bat flies in column 6, in the rows 2..16.
\ The game draws by storing character codes straight into
\ the screen memory.  The cave moves one column to the
\ left when the rows 1..17 are copied one place down in
\ memory; then only column 30 is drawn anew.  The bat has
\ hit something when a cell that it moves into does not
\ hold a blank.
\
\ What the game remembers: Y, the height of the bat, in
\ sixteenths of a row from the top of the screen (so Y /
\ 16 is its row and Y / 4 its place in quarters of a
\ row); VY, how many sixteenths it moves in a tick (less
\ than 0 is up); GAP, the top row of the gap in the
\ column of rock that came last; HIGH, the best flight.
\ Of gamekit.fth: 0 PTS, the points of this flight, and
\ 1 PTS, a copy of HIGH, so that .SC shows both; T counts
\ the ticks from 0 to 17 and round again.  A tick is 50
\ ms and the time that the work takes.  The bat moves on
\ every tick, the cave on every second one, and every
\ ninth column of the cave is rock.

\ ---- the bat ---------------------------------------------
\ The characters 144..159 are the program's own.  GLYPH!
\ gives one its shape: eight rows of eight pixels, the top
\ row first.  A row is a number in which 128 is the
\ leftmost pixel and 1 the rightmost: written in binary it
\ is the picture, 1 for a lit pixel.  The shapes go to
\ flash at once and are no words of the dictionary:
\ NOCAVE below does not take them back.
\
\ The two words below make the other characters of a
\ picture, moved down.  They use a strip of 16 rows, two
\ cells high, in memory: 16 bytes at PAD (that is the
\ address of some memory which a program may use for a
\ moment).
\ Eight rows of a picture are on the stack.  Put them
\ into the strip, k rows down from its top: clear it,
\ take the address behind the picture's last row ...
: LOWERED ( r0 .. r7 k -- ) PAD 16 0 FILL PAD + 8 +
\ ... and store the rows from the last one back to the
\ first, each a byte before the one that was stored last.
  8 0 DO 1- SWAP OVER C! LOOP DROP ;
\ Fetch eight rows of the strip, from row n on: 0 TAKE
\ is the upper cell of the strip, 8 TAKE the lower one.
: TAKE ( n -- r0 .. r7 ) PAD + 8 0 DO DUP C@ SWAP 1+ LOOP
  DROP ;
\ The bat with its wings up.  BINARY: the numbers of the
\ next lines are binary.  Outside a definition a number
\ just stays on the stack, also over the end of a line.
BINARY
10000001
11011011
11111111
01111110
00111100
00011000
00000000
00000000
\ Decimal again.  That is character 144.
DECIMAL 144 GLYPH!
\ GLYPH@ reads the eight rows back onto the stack.  The
\ picture 2 rows down still fits into the upper cell of
\ the strip: that is character 145.
144 GLYPH@ 2 LOWERED 0 TAKE 145 GLYPH!
\ 4 rows down: the upper cell is 146, the lower one 148.
144 GLYPH@ 4 LOWERED 0 TAKE 146 GLYPH! 8 TAKE 148 GLYPH!
\ 6 rows down: 147 and 149.
144 GLYPH@ 6 LOWERED 0 TAKE 147 GLYPH! 8 TAKE 149 GLYPH!
\ The bat with its wings down, the same way: 150..155.
BINARY
00100100
00111100
01111110
11111111
11011011
10000001
00000000
00000000
DECIMAL 150 GLYPH!
150 GLYPH@ 2 LOWERED 0 TAKE 151 GLYPH!
150 GLYPH@ 4 LOWERED 0 TAKE 152 GLYPH! 8 TAKE 154 GLYPH!
150 GLYPH@ 6 LOWERED 0 TAKE 153 GLYPH! 8 TAKE 155 GLYPH!
\ EMPTY forgets the two words again (all words that are
\ not saved); the shapes stay.
EMPTY
\ ---- the rock --------------------------------------------
\ A column of rock is two cells wide, and so is its end.
\ Here the rows are written in hexadecimal ($): shorter
\ to type, but the picture has to be drawn first.  # is a
\ lit pixel:
\
\   156       157        158       159
\   ########  ########   .....#..  ........
\   ########  ########   ....###.  ...#....
\   .#######  #######.   ...#####  ..###...
\   .#######  ######..   ..######  ######..
\   ..####.#  #####...   .#######  #######.
\   ...##...  ####....   .#######  ########
\   ...#....  .###....   ########  ########
\   ........  ..#.....   ########  ########
\
\ Characters 156 and 157: the end of rock that hangs.
$FF $FF $7F $7F $3D $18 $10 $00 156 GLYPH!
$FF $FF $FE $FC $F8 $F0 $70 $20 157 GLYPH!
\ Characters 158 and 159: the end of rock that stands.
$04 $0E $1F $3F $7F $7F $FF $FF 158 GLYPH!
$00 $10 $38 $FC $FE $FF $FF $FF 159 GLYPH!
\ ---- part 1: the bat flies -------------------------------
\ NOCAVE will forget everything from here on (but not the
\ shapes: they are no words).
MARKER NOCAVE
\ The height of the bat in sixteenths of a row, and how
\ many of them it moves in a tick: less than 0 is up.
VARIABLE Y  VARIABLE VY
\ The top row of the gap in the last column of rock.
VARIABLE GAP
\ The best flight.  A new variable holds anything (after
\ power-on all are 0), so it is set to 0 here.
VARIABLE HIGH  0 HIGH !
\ How many quarters of a row the bat is below the top of
\ its cell: 0..3.  (2 RSHIFT divides by 4, 3 AND leaves
\ the remainder of a division by 4.)
: QTR ( -- q ) Y @ 2 RSHIFT 3 AND ;
\ The address of the bat's cell on the screen: column 6,
\ row Y / 16.
: WHERE ( -- a ) 6 Y @ 4 RSHIFT SCR ;
\ Put character c1 into the cell at a.  If the bat is 2
\ or 3 quarters down, it reaches into the cell below (31
\ characters on in memory): that one gets c2.
: LAY ( c1 c2 a -- ) QTR 1 > IF SWAP OVER 31 + C!
\ Else c2 is not needed.
  ELSE SWAP DROP THEN C! ;
\ Take the picture of the bat at a off the screen: blanks.
: WIPE ( a -- ) BL BL ROT LAY ;
\ Draw the bat: character 144 + its quarters, and 6 more
\ for the wings down, which it has while it rises (0< is
\ -1 then, and 6 AND makes 6 of that).  The character for
\ the cell below is always 2 further on.
: SHOW QTR 144 + VY @ 0< 6 AND + DUP 2 + WHERE LAY ;
\ Is something where the bat is to be drawn?  f is 0 if
\ its cell, and the cell below if it reaches into that
\ one, hold blanks.  (All that the cave is drawn with has
\ bits that a blank has not: OR keeps them, and BL XOR
\ leaves 0 only for a blank.)
: BUMP ( -- f ) WHERE C@ QTR 1 > IF WHERE 31 + C@ OR THEN
  BL XOR ;
\ One beat of the wings: from now on the bat rises by 6
\ sixteenths in a tick.  A short high tone.
: FLAP -6 VY ! 880 20 BEEP ;
\ The bat's weight: in every tick it moves 1 sixteenth
\ more downwards than in the tick before, up to 4, a row
\ in four ticks.  Then Y takes the move.
: GLIDE VY @ 1+ 4 MIN DUP VY ! Y +! ;
\ Move the bat, whose picture is at a now: take that
\ away, let the bat glide, look what is at its new place
\ (f is not 0: it has hit something) and draw it there.
\ The bat is off the screen only for a moment, so it
\ flickers little.
: FLIT ( a -- f ) WIPE GLIDE BUMP SHOW ;
\ Part 1 goes to flash.
SAVE
\ ---- part 2: rock and air --------------------------------
\ Store character c in n cells, one below the other, from
\ address a on.  a' is the cell below the last one.
: PILE ( a n c -- a' ) ROT ROT 0 ?DO 2DUP C! 31 + LOOP
  SWAP DROP ;
\ Column 30 without rock: in row 1 the edge of the roof,
\ one of 131, 135, 139 and 143 by chance ...
: AIR 30 1 SCR 1 4 RND 4 * 131 + PILE
\ ... 15 blanks, and the edge of the floor, 140..143.
  15 BL PILE 4 RND 140 + SWAP C! ;
\ Rock in column 30 from the roof down to the gap: GAP - 2
\ full blocks, then the end of the rock, character c.
: ABOVE ( c -- a ) 30 1 SCR GAP @ 2 - 143 PILE
  1 ROT PILE ;
\ ... and from the gap down to the floor: the end of the
\ rock, then 12 - GAP full blocks.
: BELOW ( c a -- ) 1 ROT PILE 12 GAP @ - 143 PILE DROP ;
\ A column of rock in column 30, its left half (k is 0)
\ or its right half (1).  The gap is 5 rows: a smaller
\ number here and one more in BELOW make the game harder.
: ROCK ( k -- ) 156 + DUP ABOVE 5 BL PILE
\ The end below the gap is 2 characters further on.
  SWAP 2 + SWAP BELOW ;
\ The gap of the next column: up to 3 rows higher or
\ lower than the last one (7 RND is 0..6), but not above
\ row 3 and not below row 11.
: DRIFT GAP @ 7 RND + 3 - 3 MAX 11 MIN GAP ! ;
\ Column 30, the k-th of nine columns: number 0 has a new
\ gap; 0 and 1 are the halves of the rock, the rest is
\ air.
: COLUMN ( k -- ) DUP 0 = IF DRIFT THEN
  DUP 2 < IF ROCK ELSE DROP AIR THEN ;
\ Part 2 goes to flash.
SAVE
\ ---- part 3: the cave moves ------------------------------
\ Move the cave one column to the left: copy the 17 rows
\ from row 1 on one character down in memory.  (Column 0
\ of each row lands in column 30 of the row above, until
\ COLUMN draws that one anew.  The bat moves with the
\ cave: its picture is in column 5 then.)
: SCROLL 1 1 SCR 0 1 SCR 526 CMOVE ;
\ Has the bat got past a column?  Then there is rock in
\ row 2 of column 4 and none in column 5.  (Rock goes
\ down to row 2 at least.)
: PAST ( -- f ) 4 2 SCR C@ BL XOR 5 2 SCR C@ BL = AND ;
\ If so: a point.  HIGH and its copy 1 PTS get the better
\ of the two numbers.  Show both; a very high tone.
: POINT PAST IF 1 0 PTS +! TOP DUP HIGH ! 1 PTS ! .SC
  1760 30 BEEP THEN ;
\ Count the tick: T goes from 0 to 17 and round again.
\ 2 /MOD leaves the remainder and above it the half, k.
\ f is true on every second tick, when the remainder is
\ 0: then the cave is to move, and k, 0..8, counts its
\ columns.
: PULSE ( -- k f ) T @ 1+ 18 MOD DUP T ! 2 /MOD SWAP 0 = ;
\ One tick.  f is not 0 if the bat has hit something.  If
\ the cave moves: the bat's picture has gone one cell to
\ the left with it (WHERE 1-), and when the bat is in its
\ place again, the new column and the points ...
: BEAT ( -- f ) PULSE IF SCROLL WHERE 1- FLIT
\ ... else only the bat moves.
  SWAP COLUMN POINT ELSE DROP WHERE FLIT THEN ;
\ Part 3 goes to flash.
SAVE
\ ---- part 4: the game ------------------------------------
\ An empty cave.  Clear the screen, hide the cursor, and
\ let 31 columns of air come in.
: CAVERN PAGE 0 CURSOR 31 0 DO SCROLL AIR LOOP
\ The word BEST in row 0, in front of the best flight.
  17 0 AT-XY ." BEST" ;
\ A new flight: no points, the best so far, the cave ...
: ENTER 0 0 PTS ! HIGH @ 1 PTS ! CAVERN .SC
\ ... the bat in row 8 (128 sixteenths), rising.  The
\ first gap will be near row 7.  With T at 17 the first
\ tick brings the first rock.
  128 Y ! -6 VY ! 7 GAP ! 17 T ! SHOW ;
\ Take all the keys that are waiting.  f is true for Esc.
\ GKEY gives the place of the next key in the string: W,
\ space and I (the cursor key up counts as I) ...
: WINGS ( -- f ) BEGIN $" W I" GKEY
\ ... or a negative number, which ends the loop.  Each of
\ the three keys is a beat of the wings.
  DUP 0< NOT WHILE DROP FLAP REPEAT
\ -1 (no key left) becomes 0, -2 (Esc) becomes true.
  1+ ;
\ Fly: a tick every 50 ms, until Esc (f is true) or until
\ the bat has hit something (f is false).
: FLY ( -- f ) BEGIN 50 MS WINGS IF TRUE EXIT THEN
  BEAT UNTIL FALSE ;
\ Throw away the keys that are waiting.
: DRAIN BEGIN ?KEY WHILE DROP REPEAT ;
\ The bat has hit something: a long low tone, a rest,
\ and no key from before counts.
: CRASH 110 400 BEEP 600 MS DRAIN ;
\ One flight.  f is true if the game is to end: Esc
\ during the flight (?DUP copies a flag that is true) ...
: FLIGHT ( -- f ) ENTER FLY ?DUP IF EXIT THEN
\ ... or Esc as the key after it.
  CRASH KEY 27 = ;
\ The game: flights until Esc.  Then the cursor comes
\ back.
: CAVE BEGIN FLIGHT UNTIL DONE ;
\ Part 4 goes to flash.
SAVE
