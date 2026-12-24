\ trails.fth - a duel of two trails
\ for RVPC eForth, 31-column build.  GPL-3.0-only.
\
\ Type the lines in as they are (not the ones that begin
\ with a backslash).  SAVE moves what you typed so far to
\ flash and empties the RAM dictionary for the next part.
\ Start the game with TRAILS.  NOTRAILS removes it again.
\
\ Needs gamekit.fth: type that in first.
\
\ Each player steers a head that never stops and leaves a
\ trail behind.  Who runs into the wall or into a trail,
\ his own or the other one, loses the round; if both do
\ in the same step, nobody scores.  Five rounds win.
\ Left:   W up   A left   S down   D right
\ Right:  I up   J left   K down   L right, or the
\         cursor keys
\ A head cannot turn straight back.  Esc ends the game.
\
\ The screen is 31 columns (x 0..30) by 18 rows (y 0..17).
\ Row 0 has the scores.  The wall runs along rows 1 and 17
\ and columns 0 and 30; the heads move inside.  The game
\ draws by storing character codes straight into the
\ screen memory, and a head has hit something when the
\ cell it moves to does not hold a blank.
\
\ The six cells of gamekit.fth hold, for each player p:
\ p POS the screen address of his head; p DIR in its
\ first byte the direction he wants and in its second
\ byte the one of his last step (0 up, 1 left, 2 down,
\ 3 right); p PTS the rounds he has won.  T of
\ gamekit.fth is the time between two steps, in ms.

\ ---- the shapes -----------------------------------------
\ The game draws with five characters of its own (and
\ with 143, the full block).  GLYPH! gives a character
\ its shape: eight rows of eight pixels, the top row
\ first.  A row is a number in which 128 is the leftmost
\ pixel and 1 the rightmost; the $ says that it is written
\ in hexadecimal.  The shapes go to flash at once and are
\ no words of the dictionary: NOTRAILS below does not take
\ them back.  144 and 145 are the same as in blocks.fth,
\ so that both games can be in the flash together.
\ Character 144: a block with a gap around it.
$00 $7E $7E $7E $7E $7E $7E $00 144 GLYPH!
\ Character 145: a hollow box.
$00 $7E $42 $42 $42 $42 $7E $00 145 GLYPH!
\ Character 152: a ball.
$3C $7E $FF $FF $FF $FF $7E $3C 152 GLYPH!
\ Character 153: a ring.
$3C $66 $C3 $C3 $C3 $C3 $66 $3C 153 GLYPH!
\ Character 154: a diagonal cross.
$C3 $E7 $7E $3C $3C $7E $E7 $C3 154 GLYPH!
\ ---- part 1: the heads ----------------------------------
\ NOTRAILS will forget everything from here on.
MARKER NOTRAILS
\ What a step up, left, down, right adds to a screen
\ address: a row is 31 characters.
ICREATE DT -31 H, -1 H, 31 H, 1 H,
\ Draw character c where player p's head is.
: HEAD ( c p -- ) POS @ C! ;
\ Move player p's head one cell.  Where it was is trail
\ now: a block (144) for player 0, a box (145) for 1.
: HOP ( p -- ) DUP 144 + OVER HEAD
\ The direction he wants is the one of this step.
  DUP DIR C@ 2DUP SWAP DIR 1+ C!
\ Move the head's address by what the table says.
  2* DT + H@SIGNED SWAP POS +! ;
\ Player p's head has arrived.  Not on a blank: it has
\ crashed, m is p + 1, and a cross (154) is drawn ...
: ARRIVE ( p -- m ) DUP POS @ C@ BL XOR IF DUP 1+ 154
\ ... else m is 0 and the head is drawn, a ball (152) or
\ a ring (153).
  ELSE 0 OVER 152 + THEN ROT HEAD ;
\ One step of both heads.  m says who has crashed: 1 the
\ left player, 2 the right one, 3 both.
: ADV ( -- m ) 0 2 0 DO I HOP I ARRIVE OR LOOP
\ Both heads in the same cell: both have crashed.
  0 POS @ 1 POS @ = IF DROP 3 THEN ;
\ Key number n: keys 0..3 are the left player's, 4..7 the
\ right one's; then 0 up, 1 left, 2 down, 3 right.
: WANT ( n -- ) DUP 3 AND SWAP 2 RSHIFT DIR
\ Straight back from his last step?  Then not.
  2DUP 1+ C@ XOR 2 = IF 2DROP
\ Else that is where he wants to go.
  ELSE C! THEN ;
\ Take all the keys that are waiting.  f is true for Esc.
\ GKEY gives the number of the next key that is one of
\ the eight (a cursor key counts as I, J, K or L) ...
: STEER ( -- f ) BEGIN $" WASDIJKL" GKEY
\ ... or a negative number, which ends the loop.
  DUP 0< NOT WHILE WANT REPEAT
\ -1 (no key left) becomes 0, -2 (Esc) becomes true.
  1+ ;
\ Part 1 goes to flash.
SAVE
\ ---- part 2: the field ----------------------------------
\ The field.  Clear the screen, hide the cursor, show the
\ scores.
: ARENA PAGE 0 CURSOR .SC
\ The wall: fill rows 1..17 (527 characters) with full
\ blocks (143) ...
  0 1 SCR 527 143 FILL
\ ... and blank columns 1..29 of rows 2..16 again.
  17 2 DO 1 I SCR 29 BL FILL LOOP ;
\ Put player p's head in column x of row 9 ...
: PLACE ( x d p -- ) ROT 9 SCR OVER POS !
\ ... draw it, a ball (152) or a ring (153) ...
  DUP 152 + OVER HEAD
\ ... and let it face direction d: 257 * puts d in both
\ bytes, the direction wanted and the one of the last
\ step.
  DIR SWAP 257 * SWAP ! ;
\ A round begins: the field, the left head in column 5
\ going right, the right head in column 25 going left.
: SETUP ARENA 5 3 0 PLACE 25 1 1 PLACE
\ The first steps are 150 ms apart.  A tone, and time to
\ get ready.
  150 T ! 660 100 BEEP 800 MS ;
\ Wait for the time of a step; the next one is 1 ms
\ shorter, down to 60 ms.
: PACE T @ DUP MS 1- 60 MAX T ! ;
\ Part 2 goes to flash.
SAVE
\ ---- part 3: rounds and the game ------------------------
\ Steps until somebody has crashed: m says who (as ADV).
\ m is -1 if Esc ended it.
: RUN ( -- m ) BEGIN PACE STEER IF -1 EXIT THEN
\ (?DUP leaves the loop with m if it is not 0.)
  ADV ?DUP UNTIL ;
\ A point for player 2 - m, the one who did not crash.
\ If both did, that is "player -1", whose cell is in
\ fact 1 DIR: no harm, the next round sets it anew.
: SCORE ( m -- ) 2 SWAP - PTS 1 SWAP +!
\ A low tone, the new scores, a rest.
  110 400 BEEP .SC 1200 MS ;
\ One round.  f is true if Esc ended it.
: ROUND ( -- f ) SETUP RUN DUP 0< IF EXIT THEN
\ (Not Esc.)
  SCORE 0 ;
\ If somebody has five points (after Esc maybe nobody),
\ say who: 1 if it is the left player, else 2.
: WINNER TOP 4 > IF 0 PTS @ 4 > 2 + WINS THEN ;
\ The game.  Zero the scores; rounds until Esc or until
\ somebody has five.
: TRAILS G 24 0 FILL BEGIN ROUND TOP 4 > OR UNTIL
\ Cursor on again, and the winner.
  DONE WINNER ;
\ Part 3 goes to flash.
SAVE
