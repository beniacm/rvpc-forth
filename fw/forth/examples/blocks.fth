\ blocks.fth - a falling-block game for one or two
\ for RVPC eForth, 31-column build.  GPL-3.0-only.
\
\ Type the lines in as they are (not the ones that begin
\ with a backslash).  SAVE moves what you typed so far to
\ flash and empties the RAM dictionary for the next part.
\ Start the game with BLOCKS.  NOBLOCKS removes it again.
\
\ Needs gamekit.fth: type that in first.
\
\ BLOCKS shows the keys and asks for the number of
\ players.
\ Left:   A left   D right   W turn   S drop
\ Right:  J left   L right   I turn   K drop, or the
\         cursor keys left, right, up (turn), down (drop)
\ One player alone may use either set.  Space halts the
\ game until the next key, Esc ends it.
\ Two players play side by side, each in his own well:
\ the one whose well fills up first loses.  The pieces
\ fall faster with every eight rows completed.
\
\ The screen is 31 columns (x 0..30) by 18 rows (y 0..17).
\ Player 0 has the well in columns 1..10, player 1 (if
\ there is one) the well in columns 20..29; a well is rows
\ 1..16 and has a frame around it.  Right of the first
\ well: the pieces that come next, the speed (1..9), the
\ rows completed, and for one player the number of pieces
\ so far and the best number of rows since power-on.
\ The game draws by storing character codes straight into
\ the screen memory and tests for room by reading them
\ back: a cell is free if it holds a blank.
\
\ Of the 24 bytes G of gamekit.fth each player has eight,
\ at G for player 0 and at G + 8 for player 1:
\   0 column of the piece, counted from the left of the
\     well   1 its row   2 how often it is turned
\   3 its shape, 0..6   4 the shape that comes next
\   5 rows completed   6 ticks until the piece falls a row
\   7 is 1 when the well is full

\ ---- the shapes -----------------------------------------
\ The game draws with eight characters of its own, 144 to
\ 151.  GLYPH! gives a character its shape: eight rows of
\ eight pixels, the top row first.  A row is a number in
\ which 128 is the leftmost pixel and 1 the rightmost; the
\ $ says that it is written in hexadecimal.  The shapes go
\ to flash at once and are no words of the dictionary:
\ NOBLOCKS below does not take them back.  (GLYPH@ reads a
\ shape: 144 GLYPH@ leaves the eight numbers.)
\ Character 144: a block with a gap around it.
$00 $7E $7E $7E $7E $7E $7E $00 144 GLYPH!
\ Character 145: a hollow box.
$00 $7E $42 $42 $42 $42 $7E $00 145 GLYPH!
\ Character 146: a vertical line.
$18 $18 $18 $18 $18 $18 $18 $18 146 GLYPH!
\ Character 147: a horizontal line.
$00 $00 $00 $FF $FF $00 $00 $00 147 GLYPH!
\ Character 148: a corner of lines, down and left.
$00 $00 $00 $F8 $F8 $18 $18 $18 148 GLYPH!
\ Character 149: a corner of lines, up and left.
$18 $18 $18 $F8 $F8 $00 $00 $00 149 GLYPH!
\ Character 150: a corner of lines, down and right.
$00 $00 $00 $1F $1F $18 $18 $18 150 GLYPH!
\ Character 151: a corner of lines, up and right.
$18 $18 $18 $1F $1F $00 $00 $00 151 GLYPH!
\ ---- part 1: the piece ----------------------------------
\ NOBLOCKS will forget everything from here on.
MARKER NOBLOCKS
\ The player that the words below work for: 0 or 1.
VARIABLE P
\ The number of players: 1 or 2.
VARIABLE N
\ The number of pieces so far.
VARIABLE PCS
\ The best number of rows of one player alone.
VARIABLE BEST
\ The seven shapes, four cells each.  A hex digit is one
\ cell: its low two bits are the column and its high two
\ bits the row, each 0..3 for -1..2 around the turning
\ point of the piece.
ICREATE SH $A965 H, $7654 H, $9654 H, $9865 H,
\ (H, puts a 16-bit number into the dictionary.)
$A954 H, $8654 H, $A654 H,
\ Address of byte n of the player's eight.
: F ( n -- a ) P @ 3 LSHIFT + G + ;
\ The column where the player's well begins: 1 or 20.
: W ( -- x ) P @ 19 * 1+ ;
\ Cell k (0..3) of the player's piece, as it is in the
\ table: take digit k of the shape ...
: PART ( k -- dx dy ) CELLS 3 F C@ 2* SH + H@
\ ... and split it into a column ...
  SWAP RSHIFT DUP 3 AND 1-
\ ... and a row, each -1..2.
  SWAP 2 RSHIFT 3 AND 1- ;
\ The screen address of the cell that is dx columns and
\ dy rows from the piece's turning point: add the piece's
\ row, then its column and the well's.
: SPOT ( dx dy -- a ) 1 F C@ + SWAP
\ (The column can be negative: see ASIDE.)
  0 F C@SIGNED + W + SWAP SCR ;
\ Screen address of cell k of the piece: its place in the
\ table, turned by a quarter as often as byte 2 says.
: XY ( k -- a ) PART 2 F C@ 3 AND
\ (A quarter turn: column and row change places, one of
\ them changes its sign.)
  0 ?DO NEGATE SWAP LOOP SPOT ;
\ Put character c into the four cells of the piece.
: PUT ( c -- ) 4 0 DO DUP I XY C! LOOP DROP ;
\ True if all four cells of the piece are blank.
: FIT ( -- f ) -1 4 0 DO I XY C@ BL = AND LOOP ;
\ Add d to byte n (column, row or turn) if the piece has
\ room there: f is true.
: GO ( d n -- f ) F 2DUP C+! FIT IF 2DROP -1
\ No room: take d off again, f is false.
  ELSE SWAP NEGATE SWAP C+! 0 THEN ;
\ The same for the piece that is shown: wipe it, try,
\ draw it where it is now (144 = block).
: TRY ( d n -- f ) BL PUT GO 144 PUT ;
\ Part 1 goes to flash.
SAVE
\ ---- part 2: the panel and the next piece ---------------
\ The speed, 1..9: one more for every eight rows that the
\ players have completed together.
: SPD ( -- n ) G 5 + C@ G 13 + C@ +
\ (Shifting right by 3 divides by 8.)
  3 RSHIFT 1+ 9 MIN ;
\ Cursor to row y of the panel right of the first well:
\ column 13 for one player, 12 for two.
: AT ( y -- ) 14 N @ - SWAP AT-XY ;
\ Show the speed in row 7 ...
: .GAME 7 AT ." SPEED" SPD .
\ ... and the player's rows in row 11, or 13 for player 1.
  P @ 2* 11 + AT ." ROWS" 5 F C@ . ;
\ For one player alone: the pieces in row 9 ...
: .SOLO 9 AT ." PIECES" PCS @ .
\ ... and the best number of rows up to now, this game
\ included ...
  5 F C@ BEST @ MAX DUP BEST !
\ ... in row 13.
  13 AT ." BEST" . ;
\ Show all the numbers.
: STAT .GAME 2 N @ - IF .SOLO THEN ;
\ Put the piece where the shape that comes next is shown:
\ not turned, right of the first well ...
: ASIDE 0 2 F C! 14 N @ - P @ 4 LSHIFT - 0 F C!
\ ... in row 2, or 4 for player 1.
  P @ 1+ 2* 1 F C! ;
\ The shape shown there becomes the piece's: wipe it.
: DEAL 4 F C@ DUP 3 F C! BL PUT
\ Choose the shape after that one and show it; then the
\ piece has its own shape again.
  7 RND DUP 4 F C! 3 F C! 144 PUT 3 F C! ;
\ The piece waits before it falls a row: 10 ticks at
\ speed 1, 2 ticks at speed 9.
: WAIT! 11 SPD - 6 F C! ;
\ Put the piece at the top of the well: column 4, row 2.
: ATOP 4 0 F C! 2 1 F C! WAIT! ;
\ Part 2 goes to flash.
SAVE
\ ---- part 3: rows, landing, falling ---------------------
\ The next piece comes: one piece more.
: NEW ASIDE DEAL ATOP 1 PCS +! STAT
\ Draw it if there is room; if not, the well is full.
  FIT IF 144 PUT ELSE 1 7 F C! THEN ;
\ Screen address of the left end of row y of the well.
: ROW ( y -- a ) W SWAP SCR ;
\ True if none of the 10 cells of row y is blank.
: FULL ( y -- f ) ROW -1
\ (NOT turns a flag round.)
  10 0 DO OVER I + C@ BL = NOT AND LOOP
\ Drop the address, keep the flag.
  SWAP DROP ;
\ All rows above row y sink by one: from y up to row 2 ...
: SINK ( y -- ) BEGIN DUP 1 > WHILE
\ ... copy the row above into each row.
  DUP 1- ROW OVER ROW 10 CMOVE 1- REPEAT DROP ;
\ Take row y out: blank row 1 when the rows have sunk,
: ZAP ( y -- ) SINK 1 ROW 10 BL FILL
\ count the row, a high tone.
  1 5 F C+! 1500 40 BEEP ;
\ The piece has landed: it becomes boxes (145), a low
\ blip.
: LAND 145 PUT 200 15 BEEP
\ Take out every full row, then the next piece comes.
  17 1 DO I FULL IF I ZAP THEN LOOP NEW ;
\ True if a well is full: the game is over.
: DEAD ( -- f ) G 7 + C@ G 15 + C@ OR ;
\ The piece falls a row and waits again; no room: it has
\ landed.
: DOWN 1 1 TRY IF WAIT! ELSE LAND THEN ;
\ One tick of the clock for the player.  Nothing moves
\ when the game is over.
: CLOCK DEAD IF EXIT THEN
\ Count the wait down; not yet 0: nothing to do.
  -1 6 F C+! 6 F C@ IF EXIT THEN DOWN ;
\ Drop the piece: wipe it, down as far as it goes.
: FALL BL PUT BEGIN 1 1 GO NOT UNTIL LAND ;
\ Part 3 goes to flash.
SAVE
\ ---- part 4: the keys ------------------------------------
\ Turn the piece (shape 0, the square, never turns).
: TWIST 3 F C@ IF 1 2 TRY DROP THEN ;
\ Whose key is number i?  Keys 0..3 are the left
\ player's, 4..7 the right one's; one player alone has
\ all eight.  n says what it asks for.
: WHOSE ( i -- n ) DUP 2 RSHIFT N @ 1- AND P ! 3 AND ;
\ Do what the player asks for: 0 left or 1 right is -1
\ or 1 to the column,
: OBEY ( n -- ) DUP 2 < IF 2* 1- 0 TRY DROP EXIT THEN
\ 2 is turn, 3 is drop.
  2 = IF TWIST ELSE FALL THEN ;
\ Halt the game: say so in row 17, wait for any key and
\ wipe the word.
: HALT 17 AT ." PAUSE" KEY DROP 17 AT 5 SPACES ;
\ Do what key number i asks for.  The ninth key is the
\ space bar.
: ACT ( i -- ) DUP 8 = IF DROP HALT EXIT THEN
\ No piece moves when the game is over.
  DEAD IF DROP EXIT THEN WHOSE OBEY ;
\ Take all the keys that are waiting.  f is true for Esc.
\ GKEY gives the number of the next key that is one of
\ the nine (a cursor key counts as J, L, I or K) ...
: INKEY ( -- f ) BEGIN $" ADWSJLIK " GKEY
\ ... or a negative number, which ends the loop.
  DUP 0< NOT WHILE ACT REPEAT
\ -1 (no key left) becomes 0, -2 (Esc) becomes true.
  1+ ;
\ Part 4 goes to flash.
SAVE
\ ---- part 5: the frame and the first screen -------------
\ The top or the bottom of the frame around the player's
\ well, in row y: a horizontal line (147), 12 wide ...
: EDGE ( c y -- ) ROW 1- DUP 12 147 FILL
\ ... with the corner c at its left end and the corner
\ c - 2 at its right end.
  2DUP C! 11 + SWAP 2 - SWAP C! ;
\ The frame: a vertical line (146) left ...
: FRAME 17 1 DO 146 I ROW 1- C!
\ ... and right of rows 1..16 ...
  146 I ROW 10 + C! LOOP
\ ... the top with the corners 150 and 148, the bottom
\ with the corners 151 and 149.
  150 0 EDGE 151 17 EDGE ;
\ The first screen: the name of the game ...
: .NAME PAGE ." BLOCKS" CR CR
\ ... what the keys below do ...
  ."       MOVE TURN DROP" CR
\ ... and the keys of the left player.
  ." LEFT  A D   W    S" CR ;
\ The keys of the right player ...
: .MORE ." RIGHT J L   I    K" CR
\ ... who has more of them.
  ." OR THE CURSOR KEYS" CR ;
\ What one player may use ...
: .LAST ." ALONE: EITHER KEYS" CR
\ ... and the two other keys.
  ." SPACE HALT, ESC END" CR ;
\ All of that, with two empty lines ...
: HELP .NAME .MORE CR .LAST CR
\ ... and the question.
  ." 1 OR 2 PLAYERS? " ;
\ Part 5 goes to flash.
SAVE
\ ---- part 6: the game ------------------------------------
\ Wait for the answer: n is 1 or 2, or 0 for Esc.
: ASK ( -- n ) BEGIN KEY DUP 27 = IF DROP 0 EXIT THEN
\ ("1" has the code 49.)  Any other key: ask again.
  49 - DUP 2 U< NOT WHILE DROP REPEAT 1+ ;
\ Player p takes his seat: his frame, a first shape to
\ come, and his first piece.
: SEAT ( p -- ) P ! FRAME 7 RND 4 F C! NEW ;
\ A game for n players begins.  Clear the screen, hide
\ the cursor,
: OPEN ( n -- ) N ! PAGE 0 CURSOR
\ zero the players' bytes and the number of pieces,
  G 16 0 FILL 0 PCS !
\ a heading for the pieces that come next, and the seats.
  1 AT ." NEXT" N @ 0 DO I SEAT LOOP ;
\ Play: every 40 ms a tick of the clock for each player,
: PLAY BEGIN 40 MS N @ 0 DO I P ! CLOCK LOOP
\ then the keys, until Esc or a full well.
  INKEY DEAD OR UNTIL ;
\ If a well is full, say in row 15 how the game ended:
\ one player is told that it is over,
: VERDICT DEAD IF 15 AT 2 N @ - IF ." THE END"
\ two are told who has won: 2 if the left well is the
\ full one, else 1.
  ELSE G 7 + C@ 1+ WINS THEN THEN ;
\ The game.  Show the keys and ask; not after Esc:
: BLOCKS HELP ASK ?DUP IF OPEN PLAY VERDICT
\ play, and then the cursor comes back, below the panel.
  1 CURSOR 12 16 AT-XY THEN ;
\ Part 6 goes to flash.
SAVE
