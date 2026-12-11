"""Pixel-art sprites, written as text so anyone can edit them by hand.

Each sprite is a list of equal-length strings; one character = one pixel.
'.' is transparent, every other character is looked up in PALETTE.
All frames face RIGHT; the drawing code mirrors them to face left.
The tunic ('B') and its shade ('b') take the `body_color` parameter.
"""

import functools
import math

PALETTE = {
    'K': (0.10, 0.11, 0.17),   # outline
    'E': (0.10, 0.11, 0.17),   # eye, upper pixel (skin-colored when blinking)
    'e': (0.10, 0.11, 0.17),   # eye, lower pixel
    'S': (0.96, 0.77, 0.61),   # skin
    'H': (0.70, 0.78, 0.85),   # steel
    'h': (0.42, 0.50, 0.60),   # steel shadow
    'P': (0.80, 0.22, 0.28),   # plume
    'L': (0.48, 0.30, 0.18),   # leather
    'G': (1.00, 0.80, 0.42),   # gold
    'W': (0.92, 0.96, 1.00),   # blade
    'F': (0.30, 0.20, 0.14),   # boots
    'R': (0.85, 0.20, 0.30),   # heart / red
    'r': (1.00, 0.55, 0.60),   # heart highlight
    'D': (0.45, 0.75, 1.00),   # sweat drop
    'Y': (1.00, 0.90, 0.30),   # exclamation yellow
    'Z': (0.85, 0.88, 1.00),   # zzz
    # 'B' and 'b' are filled in from body_color at draw time
}

# Feet are at the bottom row; the sprite's anchor is the bottom-center.
# The bodies hold no sword: it is a joint, drawn at its angle by pose().
_STAND = [
    '..PP................',
    '.PPPKKKKK...........',
    '..PKHHHHHK..........',
    '...KHHHHHHK.........',
    '..KHHHHHHHHK........',
    '..KhHKKKKKKK........',
    '..KhKSSSSESK........',
    '..KhKSSSSeSK........',
    '...KKSSSSSSK........',
    '...KbKKKKKK.........',
    '..KbBBBBBBBK........',
    '.KSKbBBBBBBKSSSK....',
    '.KKKLLLGLLLKKKKK....',
    '...KbBBBBBBK........',
    '...KFFK.KFFK........',
    '...KKKK.KKKK........',
]

_STEP = _STAND[:14] + [
    '..KFFK...KFFK.......',
    '..KKK.....KKK.......',
]

# Leaning in, arm stretched out: used while the sword points forward.
_LUNGE = [
    '....................',
    '...PP...............',
    '..PPPKKKKK..........',
    '...PKHHHHHK.........',
    '....KHHHHHHK........',
    '...KHHHHHHHHK.......',
    '...KhHKKKKKKK.......',
    '...KhKSSSSESK.......',
    '...KhKSSSSeSK.......',
    '....KKSSSSSSK.......',
    '...KbKKKKKKKSSK.....',
    '..KbBBBBBBBBKSK.....',
    '..KbBBBBBBBK........',
    '..KKLLLGLLLK........',
    '...KFFK..KFFK.......',
    '...KKKK..KKKK.......',
]

# The sword is drawn from its shape, not from a picture, so it can be turned
# to any angle and stay crisp. Distances are in sprite pixels from the pivot,
# the middle of the grip where the hand holds it; the joint turns around it.
# (u = along the sword toward the tip, v = across it.) Upright, it is:
#
#   ..K..    tip (outline)
#   .KWK.    blade x7
#   KGGGK    guard
#   .KLK.    grip x2  <- pivot between these two rows
#   .KGK.    pommel
#   ..K..
SWORD_PARTS = (
    # (char, u from, u to, half width beyond the 1-pixel core)
    ('W', 2.0, 9.0, 0.0),       # blade
    ('G', 1.0, 2.0, 1.0),       # guard: 3 pixels wide
    ('L', -1.0, 1.0, 0.0),      # grip
    ('G', -2.0, -1.0, 0.0),     # pommel
)

# The fist closes over the grip, on top of the sword.
FIST = [
    'SSK',
    'KKK',
]

# Little emotes that float above the head, one per mood.
EMOTES = {
    'happy': [
        '.KK.KK.',
        'KRrKRRK',
        'KRRRRRK',
        '.KRRRK.',
        '..KRK..',
        '...K...',
    ],
    'sad': [
        '..K..',
        '.KDK.',
        'KDDDK',
        'KDDDK',
        '.KKK.',
    ],
    'surprised': [
        'KYK',
        'KYK',
        'KYK',
        'KKK',
        'KYK',
        'KKK',
    ],
    'sleepy': [
        '.....ZZZ',
        '......Z.',
        '.....Z..',
        '.....ZZZ',
        'ZZZZ....',
        '..Z.....',
        '.Z......',
        'Z.......',
        'ZZZZ....',
    ],
}


WIDTH = 30  # every pose is this wide: room for the sword held out in front


class Body:
    """A body frame and the point (column, row) where the hand holds the sword."""

    def __init__(self, grid, pivot):
        self.grid = [row.ljust(WIDTH, '.') for row in grid]
        self.pivot = pivot


IDLE = Body(_STAND, (16.5, 12.0))
WALK = Body(_STEP, (16.5, 12.0))
LUNGE = Body(_LUNGE, (15.5, 11.0))
FRAME_HEIGHT = len(IDLE.grid)
assert len(WALK.grid) == len(LUNGE.grid) == FRAME_HEIGHT
for _name, _grid in EMOTES.items():
    assert len({len(r) for r in _grid}) == 1, f'emote {_name}: uneven rows'

BEHIND = -0.25      # rad: raised further back than this, the sword is behind the body


def rotated_sword(angle, pivot):
    """The sword at `angle` rad, as {(column, row): char} around `pivot`.

    angle 0 points up; positive turns it forward (clockwise when facing
    right). First the core pixels (blade, guard, grip, pommel) whose
    centers fall inside each part, then a 1-pixel outline around them.
    """
    du, dv = (math.sin(angle), -math.cos(angle)), (math.cos(angle), math.sin(angle))
    # A line drawn at an angle needs to be a bit wider to stay connected.
    core = 0.5 * (abs(du[0]) + abs(du[1]))
    reach = 11
    px, py = pivot
    cells = {}
    for y in range(math.floor(py) - reach, math.floor(py) + reach + 1):
        for x in range(math.floor(px) - reach, math.floor(px) + reach + 1):
            ox, oy = x + 0.5 - px, y + 0.5 - py
            u = ox * du[0] + oy * du[1]
            v = ox * dv[0] + oy * dv[1]
            for ch, u0, u1, extra in SWORD_PARTS:
                if u0 <= u < u1 and abs(v) <= core + extra:
                    cells[(x, y)] = ch
                    break
    for (x, y) in list(cells):
        for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if n not in cells:
                cells[n] = 'K'
    return cells


@functools.lru_cache(maxsize=512)
def _pose(body_name, angle):
    body = {'idle': IDLE, 'walk': WALK, 'lunge': LUNGE}[body_name]
    grid = [list(row) for row in body.grid]
    behind = angle < BEHIND
    for (x, y), ch in rotated_sword(angle, body.pivot).items():
        if 0 <= y < FRAME_HEIGHT and 0 <= x < WIDTH:
            under = grid[y][x]
            # The arm stays in front of the pommel; behind the body, only
            # empty pixels show the sword.
            if under == '.' or (not behind and under != 'S'):
                grid[y][x] = ch
    left = math.floor(body.pivot[0] - 1.5)
    top = math.floor(body.pivot[1] - 1)
    for r, row in enumerate(FIST):
        for col, ch in enumerate(row):
            if ch != '.':
                grid[top + r][left + col] = ch
    return tuple(''.join(row) for row in grid)


def pose(body_name, angle):
    """Full frame: body 'idle', 'walk' or 'lunge' holding the sword at `angle`.

    The angle is rounded to 1/100 rad so poses can be cached.
    """
    return list(_pose(body_name, round(angle, 2)))
