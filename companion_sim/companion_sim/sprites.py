"""Pixel-art sprites, written as text so anyone can edit them by hand.

Each sprite is a list of equal-length strings; one character = one pixel.
'.' is transparent, every other character is looked up in PALETTE.
All frames face RIGHT; the drawing code mirrors them to face left.
The tunic ('B') and its shade ('b') take the `body_color` parameter.
"""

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
IDLE = [
    '..PP................',
    '.PPPKKKKK...........',
    '..PKHHHHHK......K...',
    '...KHHHHHHK....KWK..',
    '..KHHHHHHHHK...KWK..',
    '..KhHKKKKKKK...KWK..',
    '..KhKSSSSESK...KWK..',
    '..KhKSSSSeSK...KWK..',
    '...KKSSSSSSK...KWK..',
    '...KbKKKKKK....KWK..',
    '..KbBBBBBBBK..KGGGK.',
    '.KSKbBBBBBBKSSSKLK..',
    '.KKKLLLGLLLKKKKKLK..',
    '...KbBBBBBBK...KGK..',
    '...KFFK.KFFK....K...',
    '...KKKK.KKKK........',
]

WALK = [
    '..PP................',
    '.PPPKKKKK...........',
    '..PKHHHHHK......K...',
    '...KHHHHHHK....KWK..',
    '..KHHHHHHHHK...KWK..',
    '..KhHKKKKKKK...KWK..',
    '..KhKSSSSESK...KWK..',
    '..KhKSSSSeSK...KWK..',
    '...KKSSSSSSK...KWK..',
    '...KbKKKKKK....KWK..',
    '..KbBBBBBBBK..KGGGK.',
    '.KSKbBBBBBBKSSSKLK..',
    '.KKKLLLGLLLKKKKKLK..',
    '...KbBBBBBBK...KGK..',
    '..KFFK...KFFK...K...',
    '..KKK.....KKK.......',
]

ATTACK = [
    '....................',
    '...PP...............',
    '..PPPKKKKK..........',
    '...PKHHHHHK.........',
    '....KHHHHHHK........',
    '...KHHHHHHHHK.......',
    '...KhHKKKKKKK.......',
    '...KhKSSSSESK.......',
    '...KhKSSSSeSK..KK...',
    '....KKSSSSSSK.KGK...',
    '...KbKKKKKKKSSKGKKKKK',
    '..KbBBBBBBBBKSKGWWWWW',
    '..KbBBBBBBBK..KGKKKKK',
    '..KKLLLGLLLK...KK...',
    '...KFFK..KFFK.......',
    '...KKKK..KKKK.......',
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


WIDTH = 22  # all frames are padded to this width (room for the sword)


def _pad(grid):
    assert all(len(r) <= WIDTH for r in grid), 'sprite wider than WIDTH'
    return [row.ljust(WIDTH, '.') for row in grid]


IDLE, WALK, ATTACK = _pad(IDLE), _pad(WALK), _pad(ATTACK)
FRAME_HEIGHT = len(IDLE)
assert len(WALK) == len(ATTACK) == FRAME_HEIGHT
for _name, _grid in EMOTES.items():
    assert len({len(r) for r in _grid}) == 1, f'emote {_name}: uneven rows'
