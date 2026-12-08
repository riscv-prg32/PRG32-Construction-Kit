"""Controller Test: every button, the analog stick and a sound for each press (a PRG32 Python example).

Plug in a game controller and press one of its buttons, or use the keyboard and the on-screen
buttons. Each button's box turns green while it is held and plays its own note when it goes down.
The square shows the analog stick: the dot follows it, and the numbers are stick_x() and stick_y().
See docs/game_controllers.md for which controller button is which PRG32 button.
"""
import prg32

presses: int = 0      # how many times a button went down
dot_x: int = 160      # where the stick's dot is drawn
dot_y: int = 150

# The square that shows the stick: its middle, and half its size.
STICK_X: int = 160
STICK_Y: int = 150
STICK_HALF: int = 32


def off(x: int, y: int, w: int, h: int) -> None:
    """A button that is up: a grey box with a white edge."""
    prg32.rect(x, y, w, h, prg32.DARK_GRAY)
    prg32.frame(x, y, w, h, prg32.WHITE)


def on(x: int, y: int, w: int, h: int) -> None:
    """A button that is held: the same box, green."""
    prg32.rect(x, y, w, h, prg32.LIME)
    prg32.frame(x, y, w, h, prg32.WHITE)


def init() -> None:
    prg32.volume(160)


def update() -> None:
    global presses, dot_x, dot_y
    # Pressed: only the frame the button goes down. Each button has its own note.
    if prg32.pressed(prg32.UP):
        presses += 1
        prg32.note(72, voice=0, ms=80)
    if prg32.pressed(prg32.DOWN):
        presses += 1
        prg32.note(60, voice=0, ms=80)
    if prg32.pressed(prg32.LEFT):
        presses += 1
        prg32.note(64, voice=0, ms=80)
    if prg32.pressed(prg32.RIGHT):
        presses += 1
        prg32.note(67, voice=0, ms=80)
    if prg32.pressed(prg32.A):
        presses += 1
        prg32.note(76, voice=1, ms=120)
    if prg32.pressed(prg32.B):
        presses += 1
        prg32.note(79, voice=1, ms=120)
    if prg32.pressed(prg32.C):
        presses += 1
        prg32.note(81, voice=1, ms=120)
    if prg32.pressed(prg32.D):
        presses += 1
        prg32.note(84, voice=1, ms=120)
    if prg32.pressed(prg32.L):
        presses += 1
        prg32.note(55, voice=2, ms=120)
    if prg32.pressed(prg32.R):
        presses += 1
        prg32.note(57, voice=2, ms=120)
    if prg32.pressed(prg32.SELECT):
        presses += 1
        prg32.note(48, voice=3, ms=200)
    # The stick: -127..127 on each axis, drawn inside the square.
    dot_x = STICK_X + prg32.stick_x() // 4
    dot_y = STICK_Y + prg32.stick_y() // 4


def draw() -> None:
    prg32.clear(prg32.NAVY)
    prg32.text(100, 4, "CONTROLLER TEST", prg32.YELLOW, prg32.NAVY)

    # Every box grey first; a held button's box is drawn again in green.
    off(16, 22, 56, 10)       # L
    off(248, 22, 56, 10)      # R
    off(40, 50, 16, 16)       # UP
    off(20, 70, 16, 16)       # LEFT
    off(60, 70, 16, 16)       # RIGHT
    off(40, 90, 16, 16)       # DOWN
    off(264, 50, 16, 16)      # D (top)
    off(244, 70, 16, 16)      # C (left)
    off(284, 70, 16, 16)      # B (right)
    off(264, 90, 16, 16)      # A (bottom)
    off(132, 50, 56, 10)      # START / SELECT (one PRG32 button)
    if prg32.held(prg32.L):
        on(16, 22, 56, 10)
    if prg32.held(prg32.R):
        on(248, 22, 56, 10)
    if prg32.held(prg32.UP):
        on(40, 50, 16, 16)
    if prg32.held(prg32.LEFT):
        on(20, 70, 16, 16)
    if prg32.held(prg32.RIGHT):
        on(60, 70, 16, 16)
    if prg32.held(prg32.DOWN):
        on(40, 90, 16, 16)
    if prg32.held(prg32.D):
        on(264, 50, 16, 16)
    if prg32.held(prg32.C):
        on(244, 70, 16, 16)
    if prg32.held(prg32.B):
        on(284, 70, 16, 16)
    if prg32.held(prg32.A):
        on(264, 90, 16, 16)
    if prg32.held(prg32.SELECT):
        on(132, 50, 56, 10)

    # The names, next to their boxes.
    prg32.text(40, 34, "L", prg32.WHITE, prg32.NAVY)
    prg32.text(272, 34, "R", prg32.WHITE, prg32.NAVY)
    prg32.text(44, 40, "U", prg32.WHITE, prg32.NAVY)
    prg32.text(10, 74, "L", prg32.WHITE, prg32.NAVY)
    prg32.text(80, 74, "R", prg32.WHITE, prg32.NAVY)
    prg32.text(44, 108, "D", prg32.WHITE, prg32.NAVY)
    prg32.text(268, 40, "D", prg32.WHITE, prg32.NAVY)
    prg32.text(234, 74, "C", prg32.WHITE, prg32.NAVY)
    prg32.text(304, 74, "B", prg32.WHITE, prg32.NAVY)
    prg32.text(268, 108, "A", prg32.WHITE, prg32.NAVY)
    prg32.text(124, 64, "START/SELECT", prg32.WHITE, prg32.NAVY)

    # The analog stick: a square with a cross, and the dot where the stick points.
    prg32.frame(STICK_X - STICK_HALF, STICK_Y - STICK_HALF, STICK_HALF * 2, STICK_HALF * 2, prg32.WHITE)
    prg32.line(STICK_X - STICK_HALF, STICK_Y, STICK_X + STICK_HALF, STICK_Y, prg32.GRAY)
    prg32.line(STICK_X, STICK_Y - STICK_HALF, STICK_X, STICK_Y + STICK_HALF, prg32.GRAY)
    prg32.circle(dot_x, dot_y, 3, prg32.YELLOW, filled=True)
    prg32.text(16, 128, "STICK X", prg32.WHITE, prg32.NAVY)
    prg32.number(prg32.stick_x(), 16, 140, prg32.YELLOW, prg32.NAVY)
    prg32.text(16, 156, "STICK Y", prg32.WHITE, prg32.NAVY)
    prg32.number(prg32.stick_y(), 16, 168, prg32.YELLOW, prg32.NAVY)

    # A real stick (1), or only direction buttons (0).
    prg32.text(224, 128, "REAL STICK", prg32.WHITE, prg32.NAVY)
    prg32.number(prg32.has_stick(), 224, 140, prg32.YELLOW, prg32.NAVY)
    prg32.text(224, 156, "PRESSES", prg32.WHITE, prg32.NAVY)
    prg32.number(presses, 224, 168, prg32.YELLOW, prg32.NAVY)
