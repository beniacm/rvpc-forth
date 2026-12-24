#!/usr/bin/env python3
# Builds docs/paddle-study.html from the two example sources.  The code
# lines are taken from the .fth files and compared with the ones the
# comments below were written for, so the listing cannot drift apart.
import html, os, re, sys

# usage: python3 tools/mkstudy.py [OUT.html]   (default: docs/paddle-study.html)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EX = ROOT + "/fw/forth/examples/"

# (code line exactly as in the source, comment beside it)
KIT = [
("MARKER NOKIT",
 "Makes a word `NOKIT`. Running `NOKIT` later removes it again, with everything defined after it: the undo for this whole file."),
("CREATE G 24 ALLOT",
 "Makes a word `G` and sets 24 bytes aside for it. `G` leaves the address of those bytes: six cells of 4 bytes, three for each player."),
("VARIABLE T",
 "One more cell, for the timing of the game. `T` leaves its address: `T @` reads the cell, `5 T !` writes 5 into it."),
(": POS ( p -- a ) CELLS G + ;",
 "Address of player p's first cell. `CELLS` turns p into p × 4 bytes, `G +` adds where the cells begin. Player 0 gets G, player 1 gets G + 4."),
(": DIR ( p -- a ) 2 + POS ;",
 "Address of the second cell: simply `POS` of player p + 2. So the six cells lie in the order POS0 POS1 DIR0 DIR1 PTS0 PTS1."),
(": PTS ( p -- a ) 4 + POS ;",
 "Address of the third cell, the points: `POS` of p + 4."),
(": .SC 2 0 DO I 16 * 6 + 0 AT-XY I PTS @ . LOOP ;",
 "Show both scores. The loop runs twice, with `I` = 0 and then 1. `I 16 * 6 +` is column 6 or 22, `0 AT-XY` puts the cursor there in row 0, `I PTS @ .` fetches that player's points and prints them."),
(": TOP ( -- n ) 0 PTS @ 1 PTS @ MAX ;",
 "The higher of the two scores: fetch both, `MAX` keeps the larger one."),
(": WINS ( n -- ) . .\"  WINS\" ;",
 "Prints n and then the text WINS. Paddle does not use it; the other games do."),
(": DONE 1 CURSOR 10 0 AT-XY ;",
 "The end of a game: cursor on again and put in the top row between the scores, which is where `ok` will then appear."),
(": C+! ( n a -- ) DUP C@ ROT + SWAP C! ;",
 "Add n to the byte at address a (paddle does not use it). ( n a ) `DUP C@` → ( n a b ), `ROT +` → ( a b+n ), `SWAP C!` stores the sum."),
(": SEEK ( c a -- n ) COUNT 0 DO 2DUP I + C@ 95 AND =",
 "Look for key c in a string of keys. `COUNT` turns the string's address into ( address-of-first-character length ). The loop runs `I` from 0 to length − 1. `2DUP I + C@` fetches character number I, `95 AND` clears two of its bits (see `KEY#`), `=` compares it with c."),
("  IF 2DROP I UNLOOP EXIT THEN LOOP",
 "Equal: throw c and the address away, leave `I` as the answer and leave the word at once. `UNLOOP` tidies the loop up before `EXIT`."),
("  2DROP -1 ;",
 "The loop came to its end, so c is not in the string: throw both away and answer −1."),
(": KEY# ( c a -- n ) SWAP 95 AND DUP 27 =",
 "What does the key with code c mean? `95 AND` clears two bits of the code: a small letter becomes a capital (w 119 → W 87) and the cursor keys 201 to 204 become I, J, K, L. Then: is it 27, the Esc key?"),
("  IF 2DROP -2 EXIT THEN SWAP SEEK ;",
 "Esc: throw everything away and answer −2. Otherwise `SWAP` puts ( c a ) back in order and `SEEK` gives the key's place in the string, or −1."),
(": GKEY ( a -- n ) BEGIN ?KEY WHILE OVER KEY#",
 "Read keys until one means something. `?KEY` leaves ( c true ) if a key is waiting, else only ( false ); `WHILE` goes on only on true. `OVER KEY#` asks what c means: the stack is now ( a n )."),
("  DUP 1+ IF SWAP DROP EXIT THEN",
 "`DUP 1+` is 0 only if n is −1. Any other n is an answer: `SWAP DROP` removes the string's address, `EXIT` leaves with n."),
("  DROP REPEAT DROP -1 ;",
 "n was −1, a key that means nothing: drop it, and `REPEAT` goes back to `BEGIN` for the next key. When no key is left: drop the address and answer −1."),
("SAVE",
 "Moves everything typed so far from RAM to flash, where it stays when the power is off."),
]

PADDLE = [
(": HALF ( n -- e u u e ) DUP 1 AND 240 * SWAP 2/ 15 * +",
 "Four rows of pixels for two quarters side by side; n says which are lit: 1 the left one, 2 the right one. In a row, 128 is the leftmost pixel and 1 the rightmost: 240 is the left four pixels, 15 the right four. This line makes u, a full row."),
("  DUP 102 AND SWAP 2DUP SWAP ;",
 "`DUP 102 AND` makes e, the first and the last row: only the two middle pixels of each quarter (102 is 01100110 in binary). Then the rows in order: ( e u u e )."),
(": DOTS 16 0 DO I 3 AND HALF I 2 RSHIFT HALF",
 "`I` counts 0 to 15: the lit quarters, as in the characters 128 to 143. `I 3 AND` are the upper two, `I 2 RSHIFT` the lower two; each `HALF` leaves four rows."),
("  I 144 + GLYPH! LOOP ;",
 "`GLYPH!` takes the eight rows and a code: character 144 + I gets that shape, kept in flash."),
("DOTS EMPTY",
 "Make the sixteen shapes. `EMPTY` then forgets `HALF` and `DOTS` (words that are not saved); the shapes stay."),
("MARKER NOPADDLE",
 "Makes a word `NOPADDLE` that later removes the whole game again (and anything typed in after it)."),
("VARIABLE BX  VARIABLE BY",
 "Two variables: the ball's point column and its point row."),
("VARIABLE DX  VARIABLE DY",
 "The ball's direction. DX is −1 (left) or 1 (right); DY is −1 (up) or 1 (down)."),
(": PT ( x y -- a m ) OVER 1 AND OVER 1 AND 2* + >R",
 "Where on the screen is point x y? `OVER 1 AND` is 1 if x is odd: the right half of a cell. `OVER 1 AND 2*` is 2 if y is odd: the lower half. Their sum, 0 to 3, is the number of the quarter, and `>R` puts it aside on the return stack. Stack now: ( x y ). This word is followed step by step under \"One word, step by step\"."),
("  2/ SWAP 2/ SWAP SCR 1 R> LSHIFT ;",
 "`2/ SWAP 2/ SWAP` halves both numbers: the cell's column and row. `SCR` makes the address a of that character. `1 R> LSHIFT` shifts 1 left by the quarter's number: m is 1, 2, 4 or 8, the bit that stands for the quarter in the character's code."),
(": TURN ( a m -- ) OVER C@ XOR SWAP C! ;",
 "Turn bits of a character on the screen over. `OVER C@` fetches the character at a: ( a m c ). `XOR` turns the bits of m round in it: a 1 becomes 0 and a 0 becomes 1. `SWAP C!` stores the new character."),
(": DOT ( x y -- ) PT TURN ;",
 "Turn a point over: `PT` finds its character and its bit, `TURN` turns the bit round, so a lit quarter becomes dark and a dark one lit. `DOT` twice leaves the screen as it was: the same word draws and wipes."),
(": BAT ( p -- ) DUP 55 * 3 + SWAP POS @",
 "Turn the four points of player p's bat over. `DUP 55 * 3 +` makes the bat's point column from p: 3 for player 0, 58 for player 1. `SWAP POS @` fetches the bat's top row. Stack now: ( x y )."),
("  DUP 4 + SWAP DO DUP I DOT LOOP DROP ;",
 "`DUP 4 + SWAP` gives the loop its limits: `I` runs over the rows y to y+3. In each round `DUP I DOT` turns point x I over and keeps x. `DROP` throws x away at the end."),
(": SGN ( n -- s ) DUP 0< SWAP 0 > - ;",
 "The sign of n. `DUP 0<` is −1 if n is negative, else 0. `SWAP 0 >` is −1 if n is positive, else 0. The first minus the second is −1, 0 or 1."),
(": SHIFT ( s p -- ) DUP BAT SWAP OVER POS @ +",
 "Shift player p's bat by s points. `DUP BAT` takes the bat off the screen. `SWAP OVER POS @ +` adds s to its top row: ( p y )."),
("  5 MAX 29 MIN OVER POS ! BAT ;",
 "Never above row 5 (`5 MAX`) or below row 29 (`29 MIN`). `OVER POS !` stores the new row, and `BAT` draws the bat there."),
(": MOVE ( p -- ) DUP DIR @ SGN ?DUP",
 "Move a bat one point on its way. `DUP DIR @ SGN` is the way it has to go: ( p s ). `?DUP` copies s only if it is not 0: `IF` gets its flag, and a way that is not 0 is still there afterwards."),
("  IF 2DUP NEGATE SWAP DIR +! SWAP SHIFT",
 "On its way, ( p s ): `2DUP NEGATE SWAP DIR +!` adds −s to the points it has to go, which makes them one less. `SWAP SHIFT` moves the bat by s and uses up both numbers."),
("  ELSE DROP THEN ;",
 "At rest: only p is left, and `DROP` throws it away."),
(": BALL BX @ BY @ PT 16 + TURN ;",
 "Turn the ball's point over: that draws the ball, or takes it away again. `16 +` adds a second bit to m, so `TURN` also makes 144 to 159 of the character 128 to 143: the same quarters, shown as round dots. That makes the ball round. On a point of the centre line the ball shows as a gap; the point comes back when the ball has gone."),
(": FLIP ( a -- ) DUP @ NEGATE SWAP ! ;",
 "Turn the number in a cell round. ( a ) `DUP @` → ( a n ), `NEGATE` → ( a −n ), `SWAP !` stores it back. `DY FLIP` makes up of down, `DX FLIP` left of right."),
(": SERVE 30 BX ! 13 RND 2* 6 + BY ! 2 RND 2* 1- DY !",
 "A new ball in column 30. `13 RND` leaves a number from 0 to 12 by chance, so `13 RND 2* 6 +` is an even row from 6 to 30: between two points of the centre line. `2 RND 2* 1-` is −1 or 1 by chance: up or down, never level."),
("  30 T ! ;",
 "`30 T !` makes the ball wait for 30 ticks first (see `TICK`)."),
("SAVE",
 "Part 1 goes to flash. The RAM dictionary is empty again for part 2."),
(": BACK 880 20 BEEP DX FLIP ;",
 "The ball goes back: a tone of 880 Hz for 20 ms, and `DX FLIP` makes right of left."),
(": FROM ( n -- e ) DY @ 0< IF 3 SWAP - THEN 1+ ;",
 "n is the ball's row, counted from the bat's top point: 0 to 3 on the bat. This word counts it from the end that the ball comes from. If the ball flies up (`DY @ 0<`), `3 SWAP -` makes 3 − n of it, which counts from the bottom point. `1+` then makes e: 0 for the corner just outside that end, 1 for the end point, 2 to 4 for the rest of the bat."),
(": HIT ( p -- ) BY @ SWAP POS @ - FROM DUP 5 U<",
 "The ball is one column in front of player p's bat. `BY @ SWAP POS @ -` is the ball's row minus the bat's top row, and `FROM` makes e of it. `DUP 5 U<` is true if e is 0 to 4: on the bat or on its corner. (`U<` compares without sign, so a negative number counts as very big.)"),
("  IF 2 U< IF DY FLIP THEN BACK ELSE DROP THEN ;",
 "Then the ball goes back (`BACK`). If e is 0 or 1 (`2 U<`), the corner or the end point, `DY FLIP` turns up-and-down round as well, and it goes back the way it came. Else: `DROP` throws e away, nothing happens, and the ball flies on past the bat."),
(": OUT ( p -- ) 1 SWAP - PTS 1 SWAP +! .SC",
 "The ball is out at player p's end of the screen. `1 SWAP -` is 1 − p, the other player. `PTS 1 SWAP +!` adds 1 to that player's points, `.SC` shows the scores."),
("  220 200 BEEP SERVE DX FLIP ;",
 "A long low tone (220 Hz, 200 ms) and a new ball, which flies the other way."),
(": BY+ ( -- y ) BY @ DY @ + ;",
 "The row that the ball flies to: its row plus DY."),
(": RISE BY+ DUP 4 < SWAP 33 > OR",
 "Move the ball one row. First: would the new row be above 4 or below 33? `DUP 4 <` and `SWAP 33 >` leave two flags, `OR` makes one of them."),
("  IF DY FLIP 440 10 BEEP THEN",
 "Yes: the ball bounces off the wall. `DY FLIP` turns it round, and a click (440 Hz, 10 ms)."),
("  BY+ BY ! ;",
 "Work the new row out again, with the DY that is right now, and store it."),
(": BATS BX @ 4 = IF 0 HIT THEN",
 "In column 4 the ball stands in front of the left bat: let `HIT` decide for player 0."),
("  BX @ 57 = IF 1 HIT THEN ;",
 "In column 57 the same for player 1."),
(": ENDS BX @ 0 = IF 0 OUT THEN",
 "In column 0 the ball has reached the left edge of the screen: it is out at player 0's end."),
("  BX @ 61 = IF 1 OUT THEN ;",
 "In column 61 the same at player 1's end."),
(": STEP BALL RISE DX @ BX +! BATS ENDS BALL ;",
 "One move of the ball: take it away, one row, one column (`DX @ BX +!` adds DX to BX), look at the bats and at the ends, draw it. If it was out, `SERVE` has put it in the middle, and that is where it is drawn."),
(": KEYS ( -- f ) BEGIN $\" WISK\" GKEY",
 "Take all keys that are waiting. `$\" WISK\"` leaves the address of that string; `GKEY` answers 0 to 3 for the next key that is one of the four (cursor up and down count as I and K), −1 if no key is left, −2 for Esc."),
("  DUP 0< NOT WHILE 2 /MOD 4 * 2 - SWAP DIR !",
 "While the answer n is not negative: `2 /MOD` divides it by 2 and leaves the remainder and, on top, the quotient. The remainder is the player (W and S are 0 and 2, I and K are 1 and 3). `4 * 2 -` makes −2 or 2 of the quotient: two points, which is one row of text, up for W and I, down for S and K. `SWAP DIR !` stores that for the player."),
("  REPEAT 1+ ;",
 "Back for the next key. After the loop `1+` turns −1 (no key left) into 0 and −2 (Esc) into −1, which is true."),
("SAVE",
 "Part 2 goes to flash."),
(": WALLS 0 1 SCR 31 140 FILL 0 17 SCR 31 131 FILL ;",
 "The two walls. `0 1 SCR 31 140 FILL` fills the 31 characters of row 1 with 140, the cell whose lower half is lit (128 + 4 + 8). Row 17 gets 131, the upper half (128 + 1 + 2)."),
(": COURT PAGE 0 CURSOR 0 2 SCR 465 128 FILL WALLS",
 "The court. `PAGE` clears the screen, `0 CURSOR` hides the cursor. `0 2 SCR 465 128 FILL` fills the 15 rows from row 2 on (15 × 31 = 465 characters) with 128, the cell with all four quarters dark: `DOT` works only on such cells, not on blanks. Then the walls."),
("  34 5 DO 30 I DOT 2 +LOOP 0 BAT 1 BAT ;",
 "The centre line: `2 +LOOP` adds 2 to `I` each time, so `I` is 5, 7 ... 33, and every second point of column 30 is lit. Then both bats are drawn."),
(": START G 24 0 FILL 17 0 POS ! 17 1 POS ! COURT",
 "A new game. `G 24 0 FILL` sets all six cells to 0; then both bats get 17 as their top row, the middle. Then the court."),
("  1 DX ! SERVE .SC BALL ;",
 "The first ball goes to the right (`1 DX !`). `SERVE` places it, `.SC` shows the scores, `BALL` draws it."),
(": TICK 0 MOVE 1 MOVE -1 T +!",
 "One tick of the game: move both bats (a bat moves only if a key gave it points to go), then count T down by 1."),
("  T @ 0< IF 1 T ! STEP THEN ;",
 "When T has fallen below 0: set it to 1 again and move the ball. So the ball moves on every second tick, and after a serve (T = 30) it rests for about a second."),
(": PADDLE START BEGIN 30 MS TICK KEYS TOP 8 > OR",
 "The game itself. In the loop: wait 30 ms, one tick, the keys. `KEYS` leaves true for Esc, `TOP 8 >` is true when somebody has 9 points; `OR` makes one flag of the two."),
("  UNTIL DONE ;",
 "`UNTIL` goes back to `BEGIN` as long as the flag is false. After the loop the cursor comes back."),
("SAVE",
 "Part 3 goes to flash. Now `PADDLE` starts the game."),
]

def code_lines(name):
    return [l for l in open(EX + name).read().split("\n")
            if l.strip() and not l.startswith("\\")]

for name, tab in (("gamekit.fth", KIT), ("paddle.fth", PADDLE)):
    src = code_lines(name)
    mine = [c for c, _ in tab]
    if src != mine:
        for i, (a, b) in enumerate(zip(src, mine)):
            if a != b:
                sys.exit("%s line %d differs:\n  source: %r\n  here:   %r" % (name, i + 1, a, b))
        sys.exit("%s: %d code lines in the source, %d here" % (name, len(src), len(mine)))

def inline(text):
    """`x` becomes <code>x</code>; ( a b ) stack pictures stay as text."""
    out = []
    for i, part in enumerate(text.split("`")):
        part = html.escape(part, quote=False)
        out.append("<code>%s</code>" % part if i % 2 else part)
    return "".join(out)

def code_html(line):
    e = html.escape(line, quote=False)
    # the name being defined, bold
    e = re.sub(r"^(: |MARKER |CREATE |VARIABLE )(\S+)", r"\1<b>\2</b>", e)
    e = re.sub(r"(  VARIABLE )(\S+)", r"\1<b>\2</b>", e)
    # stack comment, grey
    e = re.sub(r"(\( [^)]*-- [^)]*\))", r'<span class="sc">\1</span>', e)
    return e

def listing(tab, parts, intro):
    """Tables of equal column widths.  A part's heading sits in one unbreakable box with the
    first word of the part, so that it cannot be left alone at the foot of a page."""
    def table(rows):
        return '<table class="lst"><tbody>\n%s\n</tbody></table>' % "\n".join(rows)
    words, n = [], 0                      # one list of rows for each word (a ":" line and what follows it)
    for code, com in tab:
        n += 1
        cls = "new" if not code.startswith("  ") else "cont"
        row = ('<tr class="%s"><td class="n">%d</td><td class="c"><pre>%s</pre></td><td class="k">%s</td></tr>'
               % (cls, n, code_html(code), inline(com)))
        if cls == "new":
            words.append([n, [row]])
        else:
            words[-1][1].append(row)
    cols = '<div class="cols"><span>Type this</span><span>What it does</span></div>'
    out, pending = [], []
    for i, (first, rows) in enumerate(words):
        head = intro + cols if i == 0 else ""  # the section's heading and the column titles stay with the first word
        if first in parts:
            if pending:
                out.append(table(pending)); pending = []
            head += '<h3 class="part">%s</h3>' % html.escape(parts[first])
        if head:
            out.append('<div class="keep">%s%s</div>' % (head, table(rows)))
        else:
            pending += rows
    if pending:
        out.append(table(pending))
    return "\n".join(out)

# ---- the picture of the screen -----------------------------------------
QUARTERS = " ▘▝▀▖▌▞▛▗▚▐▜▄▙▟█"           # the characters 128..143 as Unicode shows them

def screen():
    lit = set()                                     # the lit points of the court
    for y in range(5, 34, 2):
        lit.add((30, y))
    for y in range(17, 21):
        lit.add((3, y))
    for y in range(9, 13):
        lit.add((58, y))
    lit.add((41, 13))
    g = [[" "] * 31 for _ in range(18)]
    g[0][7] = "3"; g[0][23] = "5"
    for x in range(31):
        g[1][x] = QUARTERS[12]; g[17][x] = QUARTERS[3]
    for y in range(2, 17):
        for x in range(31):
            g[y][x] = QUARTERS[sum(1 << k for k in range(4) if (2 * x + (k & 1), 2 * y + (k >> 1)) in lit)]
    out = ["      text column  0    5    10   15   20   25   30",
           "      point column 0    10   20   30   40   50   60",
           "                   |    |    |    |    |    |    |"]
    notes = {0: "the scores", 1: "wall: point row 3", 2: "top of the field: point row 4",
             4: "right bat: 1 POS holds 9", 6: "the ball: BX = 41, BY = 13",
             8: "left bat: 0 POS holds 17", 16: "bottom of the field: point row 33", 17: "wall: point row 34"}
    for y in range(18):
        out.append("  row %2d, y %2d %2d  %s  %s" % (y, 2 * y, 2 * y + 1, "".join(g[y]), notes.get(y, "")))
    return html.escape("\n".join(out))

WORDS = [
 ("Stack", [
  ("DUP", "( a -- a a )", "copy the top number"),
  ("DROP", "( a -- )", "throw the top number away"),
  ("SWAP", "( a b -- b a )", "exchange the top two"),
  ("OVER", "( a b -- a b a )", "copy the second one to the top"),
  ("ROT", "( a b c -- b c a )", "bring the third one to the top"),
  ("2DUP", "( a b -- a b a b )", "copy the top two"),
  ("2DROP", "( a b -- )", "throw the top two away"),
  ("?DUP", "( a -- a a | 0 )", "copy the top number if it is not 0"),
  (">R R>", "", "put the top number aside (on the return stack), take it back; both in one word"),
 ]),
 ("Arithmetic", [
  ("+ - * /", "( a b -- c )", "add, subtract, multiply, divide"),
  ("MOD", "( a b -- r )", "the remainder of a / b"),
  ("/MOD", "( a b -- r q )", "the remainder and the quotient of a / b"),
  ("1+ 1- 2* 2/", "( a -- b )", "add 1, subtract 1, double, halve"),
  ("LSHIFT RSHIFT", "( a n -- b )", "a shifted left, right by n bits: 1 2 LSHIFT is 4, 12 2 RSHIFT is 3"),
  ("RND", "( n -- u )", "a number from 0 to n − 1, by chance"),
  ("NEGATE", "( a -- -a )", "change the sign"),
  ("MAX MIN", "( a b -- c )", "the larger, the smaller of the two"),
  ("CELLS", "( n -- n*4 )", "the size of n cells in bytes"),
 ]),
 ("Flow, inside a definition only", [
  ("IF ... ELSE ... THEN", "", "IF takes a flag: true runs the first part, false the second"),
  ("limit first DO ... LOOP", "", "repeat with I = first, first+1 ... limit−1"),
  ("DO ... n +LOOP", "", "the same in steps of n"),
  ("BEGIN ... UNTIL", "", "repeat until the flag that UNTIL takes is true"),
  ("BEGIN ... WHILE ... REPEAT", "", "repeat as long as the flag that WHILE takes is true"),
  ("EXIT", "", "leave the word now (UNLOOP first, inside DO ... LOOP)"),
 ]),
 ("Comparing and logic", [
  ("= < >", "( a b -- f )", "true if equal, less, greater"),
  ("U<", "( a b -- f )", "less, taking both as unsigned"),
  ("0<", "( a -- f )", "true if a is negative"),
  ("AND OR XOR", "( a b -- c )", "bit by bit; OR also joins two flags"),
  ("NOT", "( a -- b )", "all bits turned round: true becomes false"),
 ]),
 ("Memory", [
  ("@", "( a -- n )", "fetch the cell at address a"),
  ("!", "( n a -- )", "store n in the cell at a"),
  ("+!", "( n a -- )", "add n to the cell at a"),
  ("C@ C!", "", "the same as @ and ! for one byte"),
  ("FILL", "( a n c -- )", "store byte c n times from a on"),
  ("COUNT", "( a -- a+1 n )", "a string's first character and length"),
  ("BL", "( -- 32 )", "the code of a blank"),
 ]),
 ("Screen, keys, sound, time", [
  ("SCR", "( x y -- a )", "address of the screen cell in column x, row y"),
  ("PAGE", "( -- )", "clear the screen"),
  ("AT-XY", "( x y -- )", "put the cursor in column x, row y"),
  ("CURSOR", "( f -- )", "0 hides the cursor, 1 shows it"),
  ("GLYPH!", "( r0 ... r7 c -- )", "give character c (144 to 159) a shape: eight rows of pixels"),
  (".", "( n -- )", "print a number"),
  ('." text"', "( -- )", "print the text"),
  ('$" text"', "( -- a )", "leave the address of the text"),
  ("?KEY", "( -- c true | false )", "the next key, if one is waiting"),
  ("BEEP", "( hz ms -- )", "a tone; the program goes on meanwhile"),
  ("MS", "( n -- )", "wait n thousandths of a second"),
 ]),
 ("Defining and keeping", [
  (": name ... ;", "", "define a new word"),
  ("VARIABLE name", "", "a word that leaves the address of one cell"),
  ("CREATE name n ALLOT", "", "the same with n bytes"),
  ("MARKER name", "", "a word that removes itself and all later words"),
  ("SAVE", "", "move the new words from RAM to flash"),
  ("EMPTY", "", "forget the new words that are not saved"),
 ]),
]

def wordtable():
    out = []
    for title, ws in WORDS:
        rows = []
        for w, st, what in ws:
            left = html.escape(w, quote=False)
            if st:
                left += ' <span class="sc">%s</span>' % html.escape(st, quote=False)
            rows.append("<tr><td><code>%s</code></td><td>%s</td></tr>" % (left, html.escape(what, quote=False)))
        out.append('<div class="grp"><h4>%s</h4><table class="words"><tbody>%s</tbody></table></div>'
                   % (title, "\n".join(rows)))
    return '<div class="wordcols">%s</div>' % "\n".join(out)

TRACE = [
 ("", "5 8", "the point's column and row, put there by <code>5 8 PT</code>"),
 ("OVER", "5 8 5", "a copy of x"),
 ("1 AND", "5 8 1", "its lowest bit: 1, x is odd, so the point is in the right half of its cell"),
 ("OVER", "5 8 1 8", "a copy of y"),
 ("1 AND", "5 8 1 0", "0, y is even: the upper half"),
 ("2*", "5 8 1 0", "twice that: still 0 (for an odd y it would be 2)"),
 ("+", "5 8 1", "the number of the quarter: 0 upper left, 1 upper right, 2 lower left, 3 lower right"),
 ("&gt;R", "5 8", "put aside on the return stack"),
 ("2/ SWAP", "4 5", "half of y: the cell is in text row 4; then x to the top"),
 ("2/ SWAP", "2 4", "half of x: text column 2; then back in the order that <code>SCR</code> wants"),
 ("SCR", "a", "the address of the character in column 2, row 4"),
 ("1 R&gt;", "a 1 1", "the number 1, and the quarter's number back from the return stack"),
 ("LSHIFT", "a 2", "1 shifted left by 1 bit: 2, the bit of the upper right quarter"),
]

def trace():
    rows = "\n".join("<tr><td><code>%s</code></td><td><code>%s</code></td><td>%s</td></tr>" % t for t in TRACE)
    return ('<table class="trace"><thead><tr><th>Word</th><th>Stack after it</th><th></th></tr></thead>'
            "<tbody>%s</tbody></table>" % rows)

CSS = """
@page { size: A4; margin: 10mm 10mm 11mm 10mm; }
* { box-sizing: border-box; }
html { font-size: 10pt; }
body { font-family: Georgia, "DejaVu Serif", "Times New Roman", serif; color: #111; background: #fff;
       line-height: 1.33; max-width: 190mm; margin: 0 auto; padding: 8mm 0 12mm; }
h1 { font-size: 21pt; margin: 0 0 1mm; line-height: 1.15; }
h2 { font-size: 13pt; margin: 4mm 0 1.2mm; padding-bottom: 1mm; border-bottom: 1.2pt solid #111;
     break-after: avoid; }
h3 { font-size: 10.5pt; margin: 4mm 0 1mm; break-after: avoid; }

p { margin: 0 0 1.8mm; }
.sub { font-size: 11pt; color: #444; margin-bottom: 3mm; }
code, pre { font-family: "DejaVu Sans Mono", Menlo, Consolas, "Liberation Mono", monospace; font-size: 8.4pt; }
p code, li code, td.k code { background: #f0f0ee; padding: 0 1.5pt; border-radius: 2pt; white-space: nowrap; }
ul, ol { margin: 0 0 2.2mm; padding-left: 5.5mm; }
li { margin-bottom: 0.8mm; }
pre.box { border: 0.6pt solid #999; padding: 1.5mm 3mm; margin: 1.5mm 0 2mm; line-height: 1.18;
          break-inside: avoid; overflow-x: auto; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 0 8mm; }
.pb { break-before: page; }
table { border-collapse: collapse; width: 100%; }
th { text-align: left; font-size: 8.5pt; font-weight: bold; color: #444; padding: 0 2mm 1mm 0;
     font-family: Helvetica, Arial, "DejaVu Sans", sans-serif; }

table.lst { margin: 0; table-layout: fixed; }
.cols { font-family: Helvetica, Arial, sans-serif; font-size: 8.5pt; font-weight: bold; color: #444;
        margin: 2mm 0 0.5mm; break-after: avoid; }
.cols span:first-child { display: inline-block; width: 102mm; padding-left: 5mm; }
.keep { break-inside: avoid; }
table.lst td { vertical-align: top; padding: 0.8mm 0; }
table.lst tr { break-inside: avoid; }
table.lst tr.new td { border-top: 0.5pt solid #bbb; }
table.lst tr.cont td { padding-top: 0; }
table.lst td.n { width: 5mm; font-family: Helvetica, Arial, sans-serif; font-size: 6.5pt; color: #888;
                 padding-top: 1.4mm; }
table.lst tr.cont td.n { padding-top: 0.6mm; }
table.lst td.c { width: 97mm; padding-right: 2mm; }
table.lst td.c pre { margin: 0; white-space: pre; font-size: 7.8pt; line-height: 1.45; }
table.lst td.c b { font-weight: bold; }
table.lst td.k { font-family: Helvetica, Arial, "DejaVu Sans", sans-serif; font-size: 8pt;
                 line-height: 1.26; color: #222; }
table.lst td.k code { font-size: 7.5pt; }
h3.part { font-family: Helvetica, Arial, sans-serif; font-size: 9.5pt; margin: 3mm 0 0.5mm; }
.sc { color: #666; }

table.words td, table.trace td, table.plain td { vertical-align: top; padding: 0.35mm 3mm 0.35mm 0;
      font-size: 8.4pt; font-family: Helvetica, Arial, "DejaVu Sans", sans-serif; border-top: 0.4pt solid #ddd; }
table.words tr, table.trace tr, table.plain tr { break-inside: avoid; }
.wordcols { columns: 2; column-gap: 7mm; }
.wordcols .grp { break-inside: avoid; margin-bottom: 1.5mm; }
.wordcols h4 { font-family: Helvetica, Arial, sans-serif; font-size: 8.6pt; margin: 0 0 0.3mm; break-after: avoid; }
table.words td:nth-child(1) { width: 1%; white-space: nowrap; }
table.words td code { font-size: 7.8pt; }
table.trace { width: auto; margin: 1mm 0 2mm; }
table.trace td:nth-child(1) { width: 18mm; }
table.trace td:nth-child(2) { width: 30mm; }
table.plain { width: auto; margin: 1mm 0 3mm; }
table.plain td:first-child { white-space: nowrap; }
.note { border-left: 2pt solid #111; padding: 0.5mm 0 0.5mm 3mm; margin: 2mm 0 3mm; }
.tree { font-family: "DejaVu Sans Mono", Menlo, Consolas, monospace; font-size: 7.8pt; line-height: 1.22;
        white-space: pre; border: 0.6pt solid #999; padding: 1.5mm 3mm; margin: 1.5mm 0 2mm; break-inside: avoid; }
footer { margin-top: 0.5mm; font-size: 7.5pt; color: #555; font-family: Helvetica, Arial, sans-serif;
         border-top: 0.5pt solid #bbb; padding-top: 2mm; }
@media screen { body { padding: 10mm 6mm 16mm; } }
@media print { body { padding: 0; max-width: none; } a { color: inherit; text-decoration: none; } }
"""

TREE = """PADDLE
  START                      once: zero the cells, draw everything
    COURT                      screen, walls, centre line, bats
      WALLS  DOT  BAT
    SERVE  .SC  BALL
  30 MS                      then round and round:
  TICK
    MOVE  (for each player)    a bat, one point, if it has still to go
      SGN                        which way
      SHIFT                      take away, new row, draw
        BAT                        four points
          DOT                        turn one point over
            PT                         its character and its bit
            TURN                       turn bits of a character over
    STEP  (every second tick)  the ball, one point
      BALL                       take it away (PT, TURN)
      RISE                       one row; off a wall: DY FLIP
        BY+
      BATS                       in front of a bat?
        HIT                        on the bat: BACK; on its end: DY FLIP too
          FROM                       counted from the end it comes from
          BACK                       tone, DX FLIP
      ENDS                       at the edge of the screen?
        OUT                        a point, new ball
          .SC  SERVE
      BALL                       draw it
  KEYS                       a key gives a bat two points (one row) to go
    GKEY  (gamekit)
      KEY#
        SEEK
  TOP                        nine points yet?
  DONE                       after the loop"""

page = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Paddle: a small Forth game to study</title>
<style>%(css)s</style>
</head>
<body>

<h1>Paddle: a small Forth game to study</h1>
<p class="sub">A bat-and-ball game for two players in %(nlines)d lines of Forth, with a note beside every line.
For RVPC eForth on the Olimex RVPC, 31-column build. The code is that of the examples gamekit.fth and paddle.fth, GPL-3.0-only.</p>

<p>This is the complete program, as it is typed in at the keyboard of the machine. It is here to be read:
every line of code has, to its right, what the line does and what it leaves on the stack. The first
pages are what a newcomer to Forth needs for that; the two listings come after them.</p>

<h2>Forth in one page</h2>
<div class="two">
<div>
<h3>Words and the stack</h3>
<p>A Forth program is a row of <em>words</em> with blanks between them, carried out from left to right.
Almost anything can be a word: <code>+</code>, <code>.SC</code>, <code>+!</code> and <code>?DUP</code>
are words like <code>DUP</code>.</p>
<p>Words hand numbers to each other on the <em>stack</em>, a pile of numbers. A number in the program puts
itself on top of the pile. A word takes what it needs from the top and puts its answer back there:</p>
<pre class="box">2 3 + .      prints 5</pre>
<p><code>2</code> and <code>3</code> go on the stack, <code>+</code> takes both and leaves 5,
<code>.</code> takes the 5 and prints it. There are no brackets and no rules of precedence:
<code>2 3 + 4 *</code> is 20.</p>

<h3>New words</h3>
<pre class="box">: SQUARE ( n -- n*n ) DUP * ;
7 SQUARE .   prints 49</pre>
<p><code>:</code> begins a new word, the name comes next, <code>;</code> ends it. From then on
<code>SQUARE</code> is a word like any other. A Forth program is built this way from the bottom up: small
words first, then words that use them. The last word of this program, <code>PADDLE</code>, is the game.</p>
</div>
<div>
<h3>Stack comments</h3>
<p>Text between <code>(</code> and <code>)</code> is a comment. By custom it shows the stack before and
after the word, the top of the stack on the right:</p>
<pre class="box">( x y -- )    takes two numbers, leaves none
( n -- s )    takes one, leaves one
( -- f )      takes none, leaves a flag</pre>
<p>The notes in the listings show the stack in the same way: ( a m c ) means three numbers, c on top.
The letters used here: <b>p</b> a player (0 left, 1 right), <b>x y</b> a column and a row,
<b>c</b> the code of a character, <b>a</b> an address in memory, <b>m</b> one bit, <b>n</b> any number,
<b>s</b> a sign (−1, 0 or 1), <b>f</b> a flag.</p>

<h3>Flags</h3>
<p>A flag is a number that means yes or no: 0 is false, anything else is true. Words that compare, like
<code>=</code> and <code>&lt;</code>, leave −1 for true. <code>IF</code>, <code>WHILE</code> and
<code>UNTIL</code> take a flag from the stack.</p>

<h3>Variables and memory</h3>
<p>A variable is a word that leaves an <em>address</em>. <code>@</code> ("fetch") takes an address and
leaves what is stored there; <code>!</code> ("store") takes a number and an address:</p>
<pre class="box">VARIABLE BX
30 BX !      BX is now 30
BX @ .       prints 30</pre>
<p>A <em>cell</em> is one number in memory, 4 bytes here. <code>C@</code> and <code>C!</code> do the same
with a single byte, which is what one character on the screen is.</p>
</div>
</div>

<h2>One word, step by step</h2>
<p>The best way to read a Forth word is to write the stack down after every step. Here is
<code>PT</code> from the game, which finds a point on the screen, for the point in column 5, row 8:</p>
<pre class="box">: PT ( x y -- a m ) OVER 1 AND OVER 1 AND 2* + &gt;R
  2/ SWAP 2/ SWAP SCR 1 R&gt; LSHIFT ;</pre>
%(trace)s
<p>The answer: the address of the character in column 2, row 4, and 2, the bit of its upper right quarter.
Any line of the listings can be worked through like this with a pencil.</p>

<h2>The words that the program uses</h2>
<p>These come with the Forth. Everything else in the listings is defined there.</p>
%(words)s

<h2>The game on the screen and in memory</h2>
<p>The screen has 31 columns and 18 rows of characters, counted from 0. Sixteen of the characters, 128
to 143, are a cell cut into four quarters, each lit or dark: the code is 128 + 1 (upper left) + 2 (upper
right) + 4 (lower left) + 8 (lower right). With them the program draws <em>points</em>, 62 across and 36
down: point x y is one quarter of the character in column x/2, row y/2. <code>x y SCR</code> is the
address of the character in column x, row y; <code>C@</code> and <code>C!</code> read and change it.</p>
<pre class="box">%(screen)s</pre>
<div class="two">
<div>
<h3>Characters</h3>
<table class="plain"><tbody>
<tr><td><code>128</code> to <code>143</code></td><td>a cell with some of its four quarters lit</td></tr>
<tr><td><code>128</code></td><td>all four dark: the empty court</td></tr>
<tr><td><code>144</code> to <code>159</code></td><td>the same sixteen with round dots: the ball's cell. The machine has no shapes for these; the game makes them</td></tr>
<tr><td><code>140 131</code></td><td>lower half, upper half: the walls</td></tr>
<tr><td><code>32</code></td><td>a blank (what <code>PAGE</code> fills the screen with)</td></tr>
</tbody></table>
<h3>Keys</h3>
<table class="plain"><tbody>
<tr><td>Left bat</td><td>W up, S down</td></tr>
<tr><td>Right bat</td><td>I up, K down, or the cursor keys up and down</td></tr>
<tr><td>Esc</td><td>ends the game</td></tr>
</tbody></table>
<p>One press of a key moves a bat one row of text, which is two points. A bat is four points high; at
rest it shows as half a cell, a cell and half a cell. It sends the ball back as a wall would. But a ball
that comes from outside onto an end of a bat (down onto its top point or the corner above it, up onto its
bottom point or the corner below it) goes back the way it came. A ball that passes above or below a bat
flies on to the edge of the screen, and the other player has a point. Nine points win.</p>
</div>
<div>
<h3>What the program remembers</h3>
<table class="plain"><tbody>
<tr><td><code>p POS</code></td><td>top point row of player p's bat (5 to 29)</td></tr>
<tr><td><code>p DIR</code></td><td>points that bat has still to go: below 0 up, 0 none, above 0 down</td></tr>
<tr><td><code>p PTS</code></td><td>player p's points in the game</td></tr>
<tr><td><code>BX BY</code></td><td>the ball's point column and row</td></tr>
<tr><td><code>DX DY</code></td><td>the ball's direction: −1 or 1 each (left or right, up or down)</td></tr>
<tr><td><code>T</code></td><td>ticks until the ball moves again</td></tr>
</tbody></table>
<p><code>POS</code>, <code>DIR</code> and <code>PTS</code> are not variables but words that take the
player's number and leave an address, so one word can serve both players:
<code>0 POS @</code> is the left bat's row, <code>1 POS @</code> the right one's.</p>
</div>
</div>

%(kit)s

<h2>Who calls whom in the game</h2>
<p>The listing below goes from the small words to the big one. To see the plan, read it the other way, from
<code>PADDLE</code> down:</p>
<div class="tree">%(tree)s</div>

%(paddle)s

<h2>Things to try</h2>
<p>A word is changed by typing it in again under the same name; everything that calls it uses the new one
at once. <code>SAVE</code> keeps a change, <code>EMPTY</code> takes it back.</p>
<ol>
<li>Make every ball start in the middle row: in <code>SERVE</code>, put <code>18</code> where
<code>13 RND 2* 6 +</code> stands.</li>
<li>Make the ball twice as fast: in <code>TICK</code>, change <code>1 T !</code> to <code>0 T !</code>. Why?</li>
<li>Play to five points: which number in <code>PADDLE</code> has to change?</li>
<li>Two rows for each key press: what must stand in <code>KEYS</code> in place of <code>4 * 2 -</code>?</li>
<li>Work through <code>SGN</code> with a pencil, as shown for <code>PT</code>, for −2, for 0 and for 3.</li>
<li>Type <code>: DIAG 34 4 DO I I DOT LOOP ;</code> and <code>START DIAG</code>. What does
<code>START DIAG DIAG</code> show, and why?</li>
<li>Harder: make the bats six points high. Which words know that a bat has four points?</li>
</ol>


</body>
</html>
"""

out = page % {
    "css": CSS, "nlines": len(KIT) + len(PADDLE), "trace": trace(), "words": wordtable(), "screen": screen(), "tree": html.escape(TREE),
    "kit": listing(KIT, {}, '<h2>Listing 1: gamekit.fth, the words that games share</h2>\n<p>Paddle needs these, so they are typed in first. Type the left column, line by line, each with Enter;\nthe machine answers <code>ok</code>. A line that begins with two blanks goes on with the word of the line\nabove it.</p>\n'),
    "paddle": listing(PADDLE, dict(zip([1, 6] + [i + 2 for i, (c, _) in enumerate(PADDLE) if c == "SAVE"][:2],
                                       ["The round dots: shapes of the game's own", "Part 1: points, the bats and the ball", "Part 2: what the ball does",
                                        "Part 3: the game"])), '<h2>Listing 2: paddle.fth, the game</h2>\n<p>First it makes the shapes for the round ball. Then it comes in three parts, each small enough for the memory that new words go to. <code>SAVE</code> at the\nend of a part moves it to flash and makes room for the next.</p>\n'),
}
dst = sys.argv[1] if len(sys.argv) > 1 else ROOT + "/docs/paddle-study.html"
open(dst, "w").write(out)
print("wrote", os.path.relpath(dst, ROOT), len(out), "bytes; longest code line",
      max(len(c) for c, _ in KIT + PADDLE))
