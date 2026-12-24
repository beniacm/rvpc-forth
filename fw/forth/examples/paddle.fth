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
\ Left bat:   W up   S down   A stop
\ Right bat:  I up   K down   J stop, or the cursor
\             keys up, down and left
\ A bat keeps moving until its player presses another
\ key.  Nine points win; Esc ends the game.
\
\ The screen is 31 columns (x 0..30) by 18 rows (y 0..17).
\ Row 0 has the scores, rows 1 and 17 are the walls, the
\ ball flies in rows 2..16.  The bats are 3 cells high, in
\ columns 1 and 29.  Players are numbered 0 (left) and 1
\ (right).  The game draws by storing character codes
\ straight into the screen memory: x y SCR is the address
\ of the character in column x, row y.
\
\ The six cells of gamekit.fth hold, for each player p:
\ p POS the top row of his bat, p DIR the direction of
\ the bat (-1 up, 0 stop, 1 down), p PTS his score.
\ T of gamekit.fth counts the ticks until the ball moves
\ again.

\ ---- part 1: the bats and the ball ---------------------
\ NOPADDLE will forget everything from here on.
MARKER NOPADDLE
\ The ball: its column and its row.
VARIABLE BX  VARIABLE BY
\ Its direction: DX is -1 left or 1 right, DY is -1 up,
\ 0 level or 1 down.
VARIABLE DX  VARIABLE DY
\ Fill the bat of player p with character c: in column 1
\ or 29, from the bat's top row ...
: BAT ( c p -- ) DUP 28 * 1+ SWAP POS @
\ ... three rows down.
  DUP 3 + SWAP DO 2DUP I SCR C! LOOP 2DROP ;
\ The top row that player p's bat goes to next: one step
\ in its direction, kept between 2 and 14.
: AIM ( p -- y ) DUP DIR @ SWAP POS @ + 2 MAX 14 MIN ;
\ Put player p's bat at row y: wipe it, set the row and
\ draw it again (190 = thick vertical bar).
: BAT! ( y p -- ) BL OVER BAT SWAP OVER POS !
\ (The row is stored; p is left.)
  190 SWAP BAT ;
\ Move player p's bat one step, if that is a new row.
: MOVE ( p -- ) DUP AIM OVER POS @ OVER XOR
\ (XOR leaves 0 if the two rows are the same.)
  IF SWAP BAT! ELSE 2DROP THEN ;
\ Put character c where the ball is.
: BALL ( c -- ) BX @ BY @ SCR C! ;
\ Wipe the ball: in column 15 put the dotted centre line
\ (171) back, anywhere else a blank.
: -BALL BX @ 15 = IF 171 ELSE BL THEN BALL ;
\ Ball to the middle, flying level, after 30 ticks' rest.
: SERVE 15 BX ! 9 BY ! 0 DY ! 30 T ! ;
\ Part 1 goes to flash.
SAVE
\ ---- part 2: what the ball does -------------------------
\ The ball is on player p's bat, n rows below its top:
\ top, middle or bottom sends it up, level or down.  A
\ short high tone.
: BOUNCE ( p n -- ) 1- DY ! DROP 880 20 BEEP ;
\ Player p has missed the ball: a point for the other
\ player, the scores ...
: MISS ( p n -- ) DROP 1 SWAP - PTS 1 SWAP +! .SC
\ ... a long low tone, and the ball starts again.
  220 200 BEEP SERVE ;
\ The ball has reached player p's side.  Is its row one
\ of the three of the bat?
: HIT ( p -- ) BY @ OVER POS @ - DUP 3 U<
\ Yes or no:
  IF BOUNCE ELSE MISS THEN
\ either way the ball now flies the other way.
  DX @ NEGATE DX ! ;
\ The row that the ball flies to.
: BY+ ( -- y ) BY @ DY @ + ;
\ Move the ball one row.  Would that be outside 2..16?
: RISE BY+ DUP 2 < SWAP 16 > OR
\ Then it bounces off the wall: turn DY round, a click.
  IF DY @ NEGATE DY ! 440 10 BEEP THEN
\ Take the row.
  BY+ BY ! ;
\ In column 2 the ball is in front of the left bat,
: BATS BX @ 2 = IF 0 HIT THEN
\ in column 28 of the right one.
  BX @ 28 = IF 1 HIT THEN ;
\ Move the ball one cell: wipe it, a row, a column, the
\ bats, and draw it (166).
: STEP -BALL RISE DX @ BX +! BATS 166 BALL ;
\ Take all the keys that are waiting.  f is true for Esc.
\ GKEY gives the number of the next key that is one of
\ the six, 0..5 (a cursor key counts as I, J or K) ...
: KEYS ( -- f ) BEGIN $" WASIJK" GKEY
\ ... or a negative number, which ends the loop.  Key
\ number n belongs to player n / 3 and sets the bat's
\ direction to n mod 3 - 1: up, stop or down.
  DUP 0< NOT WHILE DUP 3 MOD 1- SWAP 3 / DIR !
\ -1 (no key left) becomes 0, -2 (Esc) becomes true.
  REPEAT 1+ ;
\ Part 2 goes to flash.
SAVE
\ ---- part 3: the game -----------------------------------
\ The walls: a horizontal line (156) along rows 1 and 17.
: WALLS 0 1 SCR 31 156 FILL 0 17 SCR 31 156 FILL ;
\ The court.  Clear the screen, hide the cursor, both
\ bats to row 8 ...
: COURT PAGE 0 CURSOR 8 0 BAT! 8 1 BAT!
\ ... the walls, and the dotted centre line (171) in
\ column 15.
  WALLS 17 2 DO 171 15 I SCR C! LOOP ;
\ A new game: zero the six cells, draw the court; the
\ first ball goes to the right.
: START G 24 0 FILL COURT 1 DX ! SERVE .SC 166 BALL ;
\ One tick: move both bats.  Count T down; below zero,
\ move the ball and wait one tick, so the ball moves on
\ every second tick.
: TICK 0 MOVE 1 MOVE -1 T +!
\ (T is 30 after a serve.)
  T @ 0 < IF 1 T ! STEP THEN ;
\ The game: a tick every 30 ms, then the keys, until Esc
\ or a score of 9.
: PADDLE START BEGIN 30 MS TICK KEYS TOP 8 > OR
\ Then the cursor comes back.
  UNTIL DONE ;
\ Part 3 goes to flash.
SAVE
