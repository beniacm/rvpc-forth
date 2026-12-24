\ paddle.fth - a bat-and-ball game for two players
\ for RVPC eForth, 31-column build.  GPL-3.0-only.
\
\ Type the lines in as they are (not the ones that begin
\ with a backslash).  SAVE moves what you typed so far to
\ flash and empties the RAM dictionary for the next part.
\ Start the game with PADDLE.  NOPADDLE removes it again.
\
\ Needs gamekit.fth: type that in first.
\
\ Left bat:   W up   S down
\ Right bat:  I up   K down, or the cursor keys up and
\             down
\ One press of a key moves a bat one row.  A bat sends
\ the ball back as a wall would.  But a ball that comes
\ from outside onto an end of a bat (down onto its top
\ point or the corner above it, up onto its bottom point
\ or the corner below it) goes back the way it came.  A
\ ball that passes above or below a bat flies on to the
\ edge of the screen; then the other player has a point.
\ Nine points win; Esc ends the game.
\
\ The game draws with points, four to a character cell:
\ the characters 128..143 are the sixteen ways to light
\ the four quarters of a cell (128 + 1 upper left + 2
\ upper right + 4 lower left + 8 lower right).  So the
\ screen of 31 x 18 cells is 62 x 36 points: x 0..61,
\ y 0..35.  Point x y lies in cell x/2 y/2, and x y SCR
\ is the address of the character of a cell.  The
\ characters 144..159 are the same sixteen with the
\ corners of the quarters cut off: round dots.  These
\ the kernel does not have: the first lines below make
\ them (see "the round dots").
\
\ Text row 0 has the scores.  The walls are the point
\ rows 3 and 34, the ball flies in rows 4..33.  The bats
\ are 4 points high, in columns 3 and 58; at rest a bat
\ has an odd top row, so it shows as half a cell, a cell
\ and half a cell.  Players are numbered 0 (left) and 1
\ (right).
\
\ The six cells of gamekit.fth hold, for each player p:
\ p POS the top point row of that bat, p DIR the points
\ that the bat has still to go (less than 0 up, more
\ down), p PTS the score.
\ T of gamekit.fth counts the ticks until the ball moves
\ again.

\ ---- the round dots -------------------------------------
\ The characters 144..159 are the program's own.  GLYPH!
\ gives one its shape: eight rows of eight pixels, the top
\ row first.  A row is a number in which 128 is the
\ leftmost pixel and 1 the rightmost.  The shapes go to
\ flash at once.  The two words below make the sixteen
\ round dots; then they are thrown away again.
\ The four rows of two quarters side by side.  n says
\ which are lit: 1 the left one, 2 the right one.  u is a
\ full row of them: 240 is the four pixels on the left,
\ 15 the four on the right ...
: HALF ( n -- e u u e ) DUP 1 AND 240 * SWAP 2/ 15 * +
\ ... and e, the first and the last row, has only the two
\ middle pixels of each quarter (102 is binary 01100110).
  DUP 102 AND SWAP 2DUP SWAP ;
\ Character 144 + m: the upper four rows are those of the
\ quarters 1 and 2 of m, the lower four those of 4 and 8.
: DOTS 16 0 DO I 3 AND HALF I 2 RSHIFT HALF
\ Now eight rows are on the stack: GLYPH! takes them.
  I 144 + GLYPH! LOOP ;
\ Make the dots.  EMPTY then forgets HALF and DOTS (all
\ words that are not saved); the shapes stay.
DOTS EMPTY
\ ---- part 1: points, the bats and the ball -------------
\ NOPADDLE will forget everything from here on.
MARKER NOPADDLE
\ The ball: its point column and its point row.
VARIABLE BX  VARIABLE BY
\ Its direction: DX is -1 left or 1 right, DY is -1 up
\ or 1 down.  The ball never flies level.
VARIABLE DX  VARIABLE DY
\ Where is point x y?  Its quarter of the cell has the
\ number (x odd: 1) + (y odd: 2), kept on the return
\ stack for a moment ...
: PT ( x y -- a m ) OVER 1 AND OVER 1 AND 2* + >R
\ ... the cell is x/2 y/2, at address a, and m is the bit
\ of the quarter: 1, 2, 4 or 8.
  2/ SWAP 2/ SWAP SCR 1 R> LSHIFT ;
\ Turn the bits m of the character at a over.
: TURN ( a m -- ) OVER C@ XOR SWAP C! ;
\ Turn point x y over: lit becomes dark, dark becomes
\ lit.  Twice leaves the screen as it was.
: DOT ( x y -- ) PT TURN ;
\ Turn the four points of player p's bat over (that draws
\ it or takes it away): in column 3 or 58, from its top
\ row ...
: BAT ( p -- ) DUP 55 * 3 + SWAP POS @
\ ... four rows down.
  DUP 4 + SWAP DO DUP I DOT LOOP DROP ;
\ The sign of n: -1, 0 or 1.
: SGN ( n -- s ) DUP 0< SWAP 0 > - ;
\ Shift player p's bat by s points: take it away, add s
\ to its top row ...
: SHIFT ( s p -- ) DUP BAT SWAP OVER POS @ +
\ ... kept between 5 and 29, and draw it again.
  5 MAX 29 MIN OVER POS ! BAT ;
\ Move player p's bat one point, if it has still to go.
\ s is the way, -1 or 1 (?DUP copies it if it is not 0).
: MOVE ( p -- ) DUP DIR @ SGN ?DUP
\ Then there is one point less to go, and the bat shifts.
  IF 2DUP NEGATE SWAP DIR +! SWAP SHIFT
\ Else only p is left to throw away.
  ELSE DROP THEN ;
\ Turn the ball's point over (draws it or takes it away)
\ and bit 16 of its character with it: that makes 144..159
\ of 128..143, the same quarters as round dots.  So the
\ ball is round.
: BALL BX @ BY @ PT 16 + TURN ;
\ Turn the number in the cell at a round: 1 becomes -1
\ and -1 becomes 1.
: FLIP ( a -- ) DUP @ NEGATE SWAP ! ;
\ A new ball: column 30, an even row from 6 to 30 by
\ chance, up or down by chance ...
: SERVE 30 BX ! 13 RND 2* 6 + BY ! 2 RND 2* 1- DY !
\ ... after 30 ticks' rest.
  30 T ! ;
\ Part 1 goes to flash.
SAVE
\ ---- part 2: what the ball does -------------------------
\ The ball goes back: a short high tone, and DX turned
\ round.
: BACK 880 20 BEEP DX FLIP ;
\ n is the ball's row, counted from the top point of the
\ bat.  Count it from the end that the ball comes from
\ instead (from the bottom point if the ball flies up),
\ and add 1: then e is 0 for the corner outside that
\ end, 1 for the end point, 2..4 for the rest of the bat.
: FROM ( n -- e ) DY @ 0< IF 3 SWAP - THEN 1+ ;
\ The ball is one column in front of player p's bat.  Is
\ it on the bat or on the corner (e is 0..4)?
: HIT ( p -- ) BY @ SWAP POS @ - FROM DUP 5 U<
\ Then it goes back; from the corner and from the end
\ point up-and-down turns round too, so it goes back the
\ way it came.  If not, it flies on past the bat.
  IF 2 U< IF DY FLIP THEN BACK ELSE DROP THEN ;
\ The ball is out at player p's end: a point for the
\ other player, the scores ...
: OUT ( p -- ) 1 SWAP - PTS 1 SWAP +! .SC
\ ... a long low tone, and a new ball, which flies the
\ other way.
  220 200 BEEP SERVE DX FLIP ;
\ The row that the ball flies to.
: BY+ ( -- y ) BY @ DY @ + ;
\ Move the ball one row.  Would that be outside 4..33?
: RISE BY+ DUP 4 < SWAP 33 > OR
\ Then it bounces off the wall: turn DY round, a click.
  IF DY FLIP 440 10 BEEP THEN
\ Take the row.
  BY+ BY ! ;
\ In column 4 the ball is in front of the left bat,
: BATS BX @ 4 = IF 0 HIT THEN
\ in column 57 of the right one.
  BX @ 57 = IF 1 HIT THEN ;
\ In column 0 the ball is out on the left,
: ENDS BX @ 0 = IF 0 OUT THEN
\ in column 61 on the right.
  BX @ 61 = IF 1 OUT THEN ;
\ Move the ball one point: take it away, a row, a column,
\ the bats, the ends, and draw it.
: STEP BALL RISE DX @ BX +! BATS ENDS BALL ;
\ Take all the keys that are waiting.  f is true for Esc.
\ GKEY gives the number of the next key that is one of
\ the four, 0..3 (cursor up and down count as I and K) ...
: KEYS ( -- f ) BEGIN $" WISK" GKEY
\ ... or a negative number, which ends the loop.  Key
\ number n belongs to player n mod 2 and gives the bat
\ (n / 2) * 4 - 2 points to go: a row up or a row down.
\ (/MOD leaves the remainder and above it the quotient.)
  DUP 0< NOT WHILE 2 /MOD 4 * 2 - SWAP DIR !
\ -1 (no key left) becomes 0, -2 (Esc) becomes true.
  REPEAT 1+ ;
\ Part 2 goes to flash.
SAVE
\ ---- part 3: the game -----------------------------------
\ The walls: the lower halves (140) of text row 1 and the
\ upper halves (131) of text row 17.
: WALLS 0 1 SCR 31 140 FILL 0 17 SCR 31 131 FILL ;
\ The court.  Clear the screen, hide the cursor, fill the
\ 15 text rows from row 2 on with cells of four dark
\ quarters (128), then the walls ...
: COURT PAGE 0 CURSOR 0 2 SCR 465 128 FILL WALLS
\ ... a point in column 30 of every odd row as the centre
\ line, and both bats.
  34 5 DO 30 I DOT 2 +LOOP 0 BAT 1 BAT ;
\ A new game: zero the six cells, both bats to row 17,
\ the court ...
: START G 24 0 FILL 17 0 POS ! 17 1 POS ! COURT
\ ... and the first ball, which goes to the right.
  1 DX ! SERVE .SC BALL ;
\ One tick: move both bats, count T down.
: TICK 0 MOVE 1 MOVE -1 T +!
\ Below zero (T is 30 after a serve): back to 1 and move
\ the ball.  So the ball moves on every second tick; with
\ 0 here it moves on every tick, twice as fast.
  T @ 0< IF 1 T ! STEP THEN ;
\ The game: a tick every 30 ms, then the keys, until Esc
\ or a score of 9.
: PADDLE START BEGIN 30 MS TICK KEYS TOP 8 > OR
\ Then the cursor comes back.
  UNTIL DONE ;
\ Part 3 goes to flash.
SAVE
