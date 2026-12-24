\ gamekit.fth - words that games share
\ for RVPC eForth.  GPL-3.0-only.
\
\ Type the lines in as they are (not the ones that begin
\ with a backslash) before a game that needs them:
\ paddle.fth, blocks.fth and trails.fth do.  SAVE moves
\ them to flash.  NOKIT removes them again, with
\ everything that was saved after them.
\
\ The kernel itself has more for games:
\   SCR ( x y -- a )   address of the character in column
\                      x, row y of the screen memory
\   CURSOR ( f -- )    hide (0) or show the cursor
\   RND ( n -- u )     a random number, 0 <= u < n
\   BEEP ( hz ms -- )  a tone, the program goes on
\   ?KEY MS AT-XY PAGE and the graphics characters
\
\ Only one game runs at a time, so all of them keep what
\ they have to remember in the same 24 bytes, G.  Two of
\ them see G as six cells, three for each player (0 is
\ the left one, 1 the right one): POS, DIR and PTS.  T
\ is one cell more, for the game's timing.
\
\ No word here or in the games is longer than three rows
\ of the screen when SEE lists it.

\ NOKIT will forget everything from here on.
MARKER NOKIT
\ 24 bytes for the game that is running.
CREATE G 24 ALLOT
\ A cell for the timing of the game that is running.
VARIABLE T
\ Address of player p's first cell: where he is.
: POS ( p -- a ) CELLS G + ;
\ Address of his second cell: where he is going.
: DIR ( p -- a ) 2 + POS ;
\ Address of his third cell: his points.
: PTS ( p -- a ) 4 + POS ;
\ Show both players' points in row 0, at columns 6 and 22.
: .SC 2 0 DO I 16 * 6 + 0 AT-XY I PTS @ . LOOP ;
\ The points of the player who has more.
: TOP ( -- n ) 0 PTS @ 1 PTS @ MAX ;
\ Say that player n has won.
: WINS ( n -- ) . ."  WINS" ;
\ The game is over: cursor on again, in the top row
\ between the points.
: DONE 1 CURSOR 10 0 AT-XY ;
\ Add n to the byte at a.
: C+! ( n a -- ) DUP C@ ROT + SWAP C! ;
\ Look for key c in the string a (as $" WSX" leaves it):
\ n is its place there, counted from 0, or -1.  Two bits
\ of each character in the string are dropped, as KEY#
\ drops them from c: 95 is $5F.
: SEEK ( c a -- n ) COUNT 0 DO 2DUP I + C@ 95 AND =
\ Found: leave with the place.
  IF 2DROP I UNLOOP EXIT THEN LOOP
\ Not in the string.
  2DROP -1 ;
\ What the key with code c means, if a is the string of
\ the game's keys: -2 for Esc, the place of the key in
\ the string, or -1.  Dropping two bits of the code makes
\ small letters capitals and makes I, J, K, L of the
\ cursor keys up, left, down, right.
: KEY# ( c a -- n ) SWAP 95 AND DUP 27 =
\ Esc has its own answer.
  IF 2DROP -2 EXIT THEN SWAP SEEK ;
\ Look at the keys that are waiting until one means
\ something: n as KEY# gives it, or -1 if no key is left.
: GKEY ( a -- n ) BEGIN ?KEY WHILE OVER KEY#
\ Not -1: that is the answer.
  DUP 1+ IF SWAP DROP EXIT THEN
\ Else take the next key.
  DROP REPEAT DROP -1 ;
\ The kit goes to flash.
SAVE
