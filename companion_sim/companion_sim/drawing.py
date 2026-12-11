"""Draw the companion and its effects with Cairo.

Only depends on pycairo + the model, so you can render to a PNG without a
window (see test/test_drawing.py) or call it from any GUI toolkit.
"""

import math
import random

import cairo

from . import sprites
from .model import (BEAM_FALL, CRACK_GROW, CRACK_LIFE, DASH_TIME, GHOST_LIFE,
                    GROUND_TILT, SPAWN_TIME, SPEED_LINES_AFTER, SWOOSH_LIFE,
                    SWOOSH_SPEED, Companion)

BEAM_GOLD = (1.0, 0.86, 0.45)

ROCKS = ((0.45, 0.39, 0.33), (0.58, 0.51, 0.43), (0.34, 0.30, 0.26))
FURY_SPEED = 50.0   # sword rad/s at which the swoosh is fully orange
LUNGE_FROM = 1.0    # rad: a sword this far forward makes the body lean in

ANCHOR_X = 7.5      # sprite column under the character's center (facing right)


def hex_to_rgb(color: str) -> tuple:
    """'#7ec8e3' -> (0.49, 0.78, 0.89). Raises ValueError if malformed."""
    c = color.strip().lstrip('#')
    if len(c) != 6:
        raise ValueError(f'expected #rrggbb, got {color!r}')
    return tuple(int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def sprite_size(px: int) -> tuple:
    """Size in screen pixels of one sprite frame drawn at `px` per pixel."""
    return sprites.WIDTH * px, sprites.FRAME_HEIGHT * px


# ---- one whole frame -------------------------------------------------------------

def draw_frame(cr, to_screen, ppm, px: int, comp: Companion, now: float,
               body_rgb=(0.49, 0.78, 0.89)) -> None:
    """Effects behind, the companion, effects in front, on a transparent
    surface. to_screen(x, y) maps world meters to surface pixels; ppm is
    pixels per meter and px screen pixels per sprite pixel."""
    draw_effects(cr, to_screen, ppm, px, comp, now, body_rgb, 'back')
    draw_companion(cr, *to_screen(comp.x, comp.y), px, comp, now, body_rgb)
    draw_effects(cr, to_screen, ppm, px, comp, now, body_rgb, 'front')


# ---- the companion itself -----------------------------------------------------

def draw_companion(cr, cx, cy, px: int, comp: Companion, now: float,
                   body_rgb=(0.49, 0.78, 0.89)) -> None:
    """Draw the companion centered on screen point (cx, cy)."""
    cx, cy = round(cx), round(cy)            # whole pixels keep the art crisp
    w, h = sprite_size(px)
    ground_top = cy - h // 2                  # where the feet touch the ground
    # In a leap the body rises above its shadow. The sprite is 2 radii tall,
    # which gives the pixels per meter.
    lift = round(comp.altitude(now) * sprites.FRAME_HEIGHT * px / (2 * comp.radius))
    if comp.is_crouching(now):
        lift = -px                            # bent knees: one pixel lower
    top = ground_top - lift
    attacking = comp.is_attacking(now)
    formed = comp.materialized(now)           # 0..1 while beaming in
    if formed <= 0.0:
        return

    palette = dict(sprites.PALETTE)
    palette['B'] = body_rgb
    palette['b'] = tuple(c * 0.7 for c in body_rgb)
    if comp.is_blinking(now) or comp.mood == 'sleepy':
        palette['E'] = palette['S']           # closed eyes: hide upper pixel

    angle = comp.sword.position
    if angle > LUNGE_FROM:
        body = 'lunge'                        # sword out in front: lean in
    elif comp.leap_active and comp.leap_took_off:
        body = 'walk'                         # legs apart, in the air
    elif comp.is_moving():
        # Alternate feet every half body-radius walked (or on a timer when
        # only turning on the spot).
        steps = comp.walk_phase / (comp.radius * 0.5)
        if abs(comp.linear) < 1e-3:
            steps = now * 6
        body = 'walk' if int(steps) % 2 else 'idle'
    else:
        body = 'idle'
    frame = sprites.pose(body, angle)

    cr.save()
    cr.set_antialias(cairo.ANTIALIAS_NONE)

    # Shadow under the feet: on the ground, smaller the higher we are.
    shrink = 1 / (1 + max(lift, 0) / (1.5 * h))
    cr.save()
    cr.translate(cx, ground_top + h - px // 2)
    cr.scale(formed * shrink, 0.25 * formed * shrink)
    cr.arc(0, 0, 5 * px, 0, 2 * math.pi)
    cr.restore()
    cr.set_source_rgba(0, 0, 0, 0.3)
    cr.fill()

    if formed < 1.0:
        _draw_materializing(cr, cx, top, px, frame, palette, comp.facing, formed)
        cr.restore()
        return

    # Sprite, mirrored with a negative x scale when facing left.
    cr.save()
    _sprite_transform(cr, cx, top, px, comp.facing)
    _draw_grid(cr, frame, 0, 0, px, palette)
    _draw_swoosh(cr, px, getattr(sprites, body.upper()).pivot, comp.sword, now)
    cr.restore()

    if attacking and comp.combo >= 2:
        _draw_combo(cr, cx + comp.facing * 9 * px, top + 2 * px, comp, px)

    if comp.show_emote(now):
        emote = sprites.EMOTES[comp.mood]
        ew = len(emote[0]) * px
        bob = round(math.sin(now * 4) * px)
        _draw_grid(cr, emote, cx - ew // 2, top - (len(emote) + 2) * px + bob,
                   px, sprites.PALETTE, outline=True)

    cr.restore()

    if comp.speech:
        # Bubbles go to the right, unless that runs off the drawing area.
        x = cx + 3 * px
        if x + bubble_width(comp.speech, px) > cr.clip_extents()[2]:
            x = cx - 3 * px - bubble_width(comp.speech, px) + 3 * px
        _draw_bubble(cr, x, top - px, comp.speech, px)


def _draw_materializing(cr, cx, top, px, frame, palette, facing, formed):
    """Build the sprite row by row from the feet up, white-hot at first."""
    rows = len(frame)
    shown = math.ceil(rows * formed)              # rows visible so far
    edge = top + (rows - shown) * px              # y of the scan line
    cr.save()
    cr.rectangle(cx - 64 * px, edge, 128 * px, rows * px)
    cr.clip()
    cr.save()
    _sprite_transform(cr, cx, top, px, facing)
    _draw_grid(cr, frame, 0, 0, px, palette)
    # Cool down from white to the real colors as more of the body appears.
    cr.push_group()
    _draw_grid(cr, frame, 0, 0, px, {k: (1, 1, 1) for k in palette})
    cr.pop_group_to_source()
    cr.paint_with_alpha(0.9 * (1 - formed) ** 0.6)
    cr.restore()
    cr.restore()
    # The bright scan line, a little wider than the row it is building.
    row = frame[rows - shown] if shown <= rows else ''
    cols = [c for c, ch in enumerate(row) if ch != '.']
    if cols:
        cr.save()
        _sprite_transform(cr, cx, top, px, facing)
        cr.set_source_rgba(1.0, 0.97, 0.8, 0.95)
        cr.rectangle((cols[0] - 1) * px, (rows - shown) * px,
                     (cols[-1] - cols[0] + 3) * px, px)
        cr.fill()
        cr.restore()


def _sprite_transform(cr, cx, top, px, facing):
    """Move to the sprite's top-left; mirror it when facing left."""
    cr.translate(cx, top)
    cr.scale(facing, 1)
    cr.translate(-ANCHOR_X * px, 0)


# ---- dash effects -------------------------------------------------------------

def draw_effects(cr, to_screen, ppm, px, comp: Companion, now: float,
                 body_rgb=(0.49, 0.78, 0.89), layer='back') -> None:
    """Dash leftovers. layer='back' goes under the companion, 'front' over.

    to_screen(x, y) maps world meters to surface pixels; ppm is pixels/meter.
    """
    cr.save()
    if layer == 'back':
        _draw_cracks(cr, to_screen, ppm, px, comp, now)
        _draw_beam(cr, to_screen, ppm, px, comp, now)
        _draw_spawn_rings(cr, to_screen, ppm, px, comp, now)
        _draw_speed_lines(cr, to_screen, ppm, px, comp, now)
        _draw_ghosts(cr, to_screen, px, comp, now, body_rgb)
        _draw_impact_ring(cr, to_screen, ppm, px, comp, now)
        _draw_particles(cr, to_screen, px, comp, now, 'dust')
        _draw_particles(cr, to_screen, px, comp, now, 'rock')   # behind the body
    else:
        _draw_particles(cr, to_screen, px, comp, now, 'spark')
        _draw_particles(cr, to_screen, px, comp, now, 'mote')
    cr.restore()


# ---- spawn effects ----------------------------------------------------------------

def _draw_beam(cr, to_screen, ppm, px, comp, now):
    """A column of light from the top of the world down to the feet."""
    t = now - comp.spawn_start
    if not 0 <= t < SPAWN_TIME:
        return
    sx, top = to_screen(comp.x, comp.height)
    _, feet = to_screen(comp.x, comp.y - comp.radius * 0.85)
    if t < BEAM_FALL:                               # striking down
        reach = (t / BEAM_FALL) ** 2                # accelerating
        bottom = top + (feet - top) * reach
        strength = 1.0
    else:                                           # landed: fade and narrow
        bottom = feet
        strength = (1 - (t - BEAM_FALL) / (SPAWN_TIME - BEAM_FALL)) ** 1.2
    flash = max(0.0, 1 - abs(t - BEAM_FALL) / 0.12)    # thick at impact
    flicker = 1 + 0.08 * math.sin(now * 50)
    r_px = comp.radius * ppm
    # Fade out by getting thinner, not just dimmer: dim gold looks muddy.
    width = r_px * (0.12 + 0.88 * strength + 0.6 * flash) * flicker
    glow = strength ** 0.5

    cr.save()
    cr.set_antialias(cairo.ANTIALIAS_NONE)
    cr.set_operator(cairo.OPERATOR_ADD)      # light adds up, like real glow
    # Stacked, pixel-snapped bands: wide faint glow -> bright white core.
    for scale, color, alpha in ((1.6, BEAM_GOLD, 0.22), (0.8, BEAM_GOLD, 0.45),
                                (0.3, (1, 1, 1), 0.95)):
        w = max(px, round(width * scale / px) * px)
        cr.set_source_rgba(*color, alpha * glow)
        cr.rectangle(round(sx - w / 2), top, w, bottom - top)
        cr.fill()
    if t < BEAM_FALL:                               # glowing head of the beam
        head = round(width * 0.7)
        cr.set_source_rgba(1, 1, 1, 0.9)
        cr.rectangle(round(sx - head / 2), bottom - head, head, head)
        cr.fill()
    else:                                           # pool of light on the ground
        cr.set_antialias(cairo.ANTIALIAS_DEFAULT)
        cr.translate(sx, feet)
        cr.scale(1.0, 0.3)
        glow = cairo.RadialGradient(0, 0, 0, 0, 0, r_px * 1.8)
        glow.add_color_stop_rgba(0, *BEAM_GOLD, 0.7 * strength)
        glow.add_color_stop_rgba(1, *BEAM_GOLD, 0.0)
        cr.set_source(glow)
        cr.arc(0, 0, r_px * 1.8, 0, 2 * math.pi)
        cr.fill()
    cr.restore()


def _draw_spawn_rings(cr, to_screen, ppm, px, comp, now):
    """Two golden shockwaves on the ground when the beam lands."""
    sx, sy = to_screen(comp.x, comp.y - comp.radius * 0.85)
    for delay in (0.0, 0.12):
        age = (now - comp.spawn_start - BEAM_FALL - delay) / 0.5
        if not 0 <= age < 1:
            continue
        cr.save()
        cr.set_antialias(cairo.ANTIALIAS_DEFAULT)
        cr.translate(sx, sy)
        cr.scale(1.0, 0.3)
        cr.arc(0, 0, comp.radius * ppm * (0.5 + 2.8 * age), 0, 2 * math.pi)
        cr.restore()
        cr.set_source_rgba(*BEAM_GOLD, 0.9 * (1 - age))
        cr.set_line_width(max(1.0, px * 2.0 * (1 - age)))
        cr.stroke()


def _draw_speed_lines(cr, to_screen, ppm, px, comp, now):
    since = now - comp.dash_start
    if not 0 <= since < DASH_TIME + SPEED_LINES_AFTER:
        return
    fade = 1.0 if since < DASH_TIME else 1 - (since - DASH_TIME) / SPEED_LINES_AFTER
    ux, uy = comp.dash_direction()
    nx, ny = -uy, ux                                   # perpendicular
    r = comp.radius
    rng = random.Random(int(comp.dash_start * 1000))   # same lines every frame
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    for _ in range(8):
        side = rng.uniform(-0.9, 0.9) * r
        back = rng.uniform(0.3, 1.0) * r
        length = rng.uniform(1.2, 3.0) * r
        x0 = comp.x - ux * back + nx * side
        y0 = comp.y - uy * back + ny * side
        a = to_screen(x0, y0)
        b = to_screen(x0 - ux * length, y0 - uy * length)
        grad = cairo.LinearGradient(*a, *b)            # bright at the front
        grad.add_color_stop_rgba(0, 1, 1, 1, 0.7 * fade)
        grad.add_color_stop_rgba(1, 1, 1, 1, 0.0)
        cr.set_source(grad)
        cr.set_line_width(max(1.0, px * rng.uniform(0.4, 0.9)))
        cr.move_to(*a)
        cr.line_to(*b)
        cr.stroke()


def _draw_ghosts(cr, to_screen, px, comp, now, body_rgb):
    """Afterimages: the attack pose as a glowing, fading silhouette."""
    # Saturated body color for the fill, a lighter rim: reads on any background.
    fill = tuple(min(1.0, 0.25 + 1.05 * c) for c in body_rgb)
    rim = tuple(0.4 * c + 0.6 for c in body_rgb)
    silhouette = {k: fill for k in sprites.PALETTE}
    silhouette.update(B=fill, b=fill, K=rim)
    h = sprites.FRAME_HEIGHT * px
    cr.set_antialias(cairo.ANTIALIAS_NONE)
    for x, y, t, facing, angle in comp.trail:
        alpha = 0.6 * max(0.0, 1 - (now - t) / GHOST_LIFE) ** 1.5
        if alpha <= 0:
            continue
        sx, sy = (round(v) for v in to_screen(x, y))
        cr.save()
        cr.push_group()
        _sprite_transform(cr, sx, sy - h // 2, px, facing)
        _draw_grid(cr, sprites.pose('lunge', angle), 0, 0, px, silhouette)
        cr.pop_group_to_source()
        cr.paint_with_alpha(alpha)
        cr.restore()


def _draw_impact_ring(cr, to_screen, ppm, px, comp, now):
    """Flat shockwaves on the ground where a dash or a leap lands."""
    for x, y, born, size, life in comp.impacts:
        age = (now - born) / life
        if not 0 <= age < 1:
            continue
        sx, sy = to_screen(x, y - comp.radius * 0.85)      # at the feet
        radius = comp.radius * ppm * size * (0.4 + 2.2 * age)
        cr.save()
        cr.set_antialias(cairo.ANTIALIAS_DEFAULT)
        cr.translate(sx, sy)
        cr.scale(1.0, 0.3)
        cr.arc(0, 0, radius, 0, 2 * math.pi)
        cr.restore()
        cr.set_source_rgba(1.0, 0.95, 0.8, 0.9 * (1 - age))
        cr.set_line_width(max(1.0, px * 2.0 * size * (1 - age)))
        cr.stroke()


def _draw_cracks(cr, to_screen, ppm, px, comp, now):
    """Where a leap landed: a dent and jagged cracks spreading out.

    The cracks lie on the ground, seen at an angle (depth squashed by
    GROUND_TILT). They shoot out in CRACK_GROW seconds, glow hot from the
    impact for a moment, then fade.
    """
    cr.save()
    cr.set_antialias(cairo.ANTIALIAS_NONE)
    cr.set_line_cap(cairo.LINE_CAP_SQUARE)
    cr.set_line_join(cairo.LINE_JOIN_MITER)
    for x, feet, born, lines in comp.cracks:
        t = now - born
        if not 0 <= t < CRACK_LIFE:
            continue
        fade = min(1.0, (CRACK_LIFE - t) / (0.4 * CRACK_LIFE))
        grow = min(1.0, t / CRACK_GROW)
        heat = max(0.0, 1 - t / 0.5)
        sx, sy = to_screen(x, feet)

        def point(across, depth):
            return round(sx + across * ppm), round(sy + depth * ppm * GROUND_TILT)

        # the dent
        cr.save()
        cr.translate(sx, sy)
        cr.scale(1.0, GROUND_TILT)
        cr.arc(0, 0, 0.3 * comp.radius / 0.6 * ppm, 0, 2 * math.pi)
        cr.restore()
        cr.set_source_rgba(0.12, 0.09, 0.07, 0.45 * fade)
        cr.fill()
        # dark cracks, then the same lines glowing hot right after the impact
        for width, color in ((px, (0.10, 0.08, 0.07, 0.9 * fade)),
                             (px, (1.0, 0.55 + 0.35 * heat, 0.15, heat * fade))):
            if color[3] <= 0:
                continue
            cr.set_source_rgba(*color)
            cr.set_line_width(width)
            for line in lines:
                shown = max(2, math.ceil(len(line) * grow))
                cr.move_to(*point(*line[0]))
                for p in line[1:shown]:
                    cr.line_to(*point(*p))
                cr.stroke()
    cr.restore()


def _draw_particles(cr, to_screen, px, comp, now, kind):
    cr.set_antialias(cairo.ANTIALIAS_NONE)
    for p in comp.particles:
        if p.kind != kind:
            continue
        age = p.age(now)
        if not 0 <= age < 1:
            continue
        sx, sy = to_screen(p.x, p.y)
        if kind == 'dust':                             # grows and fades
            size = p.size * px * (1 + age)
            cr.set_source_rgba(0.86, 0.82, 0.74, 0.7 * (1 - age))
        elif kind == 'rock':                           # a chunk of ground
            size = p.size * px
            color = ROCKS[int(p.size * 10) % len(ROCKS)]
            fade = min(1.0, (1 - age) / 0.25)
            x0, y0 = round(sx - size / 2), round(sy - size / 2)
            n = max(1, round(size))
            cr.set_source_rgba(*sprites.PALETTE['K'], fade)    # outline
            cr.rectangle(x0 - px // 2, y0 - px // 2, n + px // 2 * 2, n + px // 2 * 2)
            cr.fill()
            cr.set_source_rgba(*color, fade)
            cr.rectangle(x0, y0, n, n)
            cr.fill()
            continue
        elif kind == 'mote':                           # twinkling light
            size = p.size * px
            twinkle = 0.6 + 0.4 * math.sin((now - p.born) * 25 + p.size * 7)
            cr.set_source_rgba(1.0, 0.95, 0.7, twinkle * (1 - age))
        else:                                          # yellow -> orange
            size = p.size * px
            cr.set_source_rgba(1.0, 0.95 - 0.45 * age, 0.5 - 0.4 * age,
                               1 - age * age)
        cr.rectangle(round(sx - size / 2), round(sy - size / 2),
                     max(1, round(size)), max(1, round(size)))
        cr.fill()


def _draw_grid(cr, grid, left, top, px, palette, outline=False):
    if outline:   # 1-pixel dark border so it reads on any wallpaper
        cr.set_source_rgb(*sprites.PALETTE['K'])
        for r, row in enumerate(grid):
            for c, ch in enumerate(row):
                if ch != '.':
                    cr.rectangle(left + (c - 1) * px, top + (r - 1) * px,
                                 3 * px, 3 * px)
        cr.fill()
    for r, row in enumerate(grid):
        for c, ch in enumerate(row):
            if ch == '.':
                continue
            cr.set_source_rgb(*palette[ch])
            cr.rectangle(left + c * px, top + r * px, px, px)
            cr.fill()


def _draw_swoosh(cr, px, pivot, sword, now):
    """The arc the blade swept in the last moments (sprite coordinates).

    It comes from the joint's own recent motion, not from a canned
    animation: whatever moves the sword fast enough (the attack service,
    or later a controller) leaves a swoosh. Faster is thicker and more
    orange; older parts fade.
    """
    cr.save()
    cr.set_antialias(cairo.ANTIALIAS_DEFAULT)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    ox, oy = pivot[0] * px, pivot[1] * px
    for (_, q0, _), (t1, q1, v1) in zip(sword.history, sword.history[1:]):
        speed = abs(v1)
        if speed < SWOOSH_SPEED or q0 == q1:
            continue
        fade = 1 - (now - t1) / SWOOSH_LIFE
        if fade <= 0:
            continue
        fury = min(speed / FURY_SPEED, 1.0)
        cr.set_source_rgba(1.0, 1.0 - 0.45 * fury, 1.0 - 0.8 * fury, 0.85 * fade)
        cr.set_line_width((1.5 + 1.5 * fury) * px)
        # joint angle 0 points up: that is -90 degrees for cairo (y down)
        a0, a1 = sorted((q0 - math.pi / 2, q1 - math.pi / 2))
        cr.new_sub_path()
        cr.arc(ox, oy, 8 * px, a0, a1)
        cr.stroke()
    cr.restore()


def _draw_combo(cr, x, y, comp, px):
    """'x5' plus the measured call rate, e.g. '4.8/s', next to the sword."""
    cr.save()
    cr.set_antialias(cairo.ANTIALIAS_DEFAULT)
    cr.select_font_face('Monospace', cairo.FONT_SLANT_NORMAL,
                        cairo.FONT_WEIGHT_BOLD)
    for i, (text, size) in enumerate([(f'x{comp.combo}', 4 * px),
                                      (f'{comp.attack_rate:.1f}/s', 2.5 * px)]):
        cr.set_font_size(size)
        ext = cr.text_extents(text)
        tx = x - ext.width / 2 - ext.x_bearing
        ty = y + i * 4 * px
        cr.move_to(tx, ty)
        cr.text_path(text)
        cr.set_source_rgb(*sprites.PALETTE['K'])
        cr.set_line_width(px)
        cr.stroke_preserve()
        cr.set_source_rgb(*sprites.PALETTE['G'])
        cr.fill()
    cr.restore()


def _bubble_font(cr, px):
    cr.select_font_face('Monospace', cairo.FONT_SLANT_NORMAL,
                        cairo.FONT_WEIGHT_BOLD)
    cr.set_font_size(max(10, 3 * px))


_MEASURE = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))


def bubble_width(text: str, px: int) -> int:
    """How far right of the companion a speech bubble reaches, in pixels."""
    _bubble_font(_MEASURE, px)
    return math.ceil(_MEASURE.text_extents(text).width + 4 * px) + 3 * px


def _draw_bubble(cr, x, y, text, px):
    """Pixel-style speech bubble whose bottom-left corner is at (x, y)."""
    cr.save()
    cr.set_antialias(cairo.ANTIALIAS_NONE)
    _bubble_font(cr, px)
    ext = cr.text_extents(text)
    pad = 2 * px
    w = math.ceil(ext.width + 2 * pad)
    h = math.ceil(ext.height + 2 * pad)
    x, y = round(x), round(y - h - 2 * px)

    ink = sprites.PALETTE['K']
    # Border, then fill one pixel inside: a chunky pixel-art outline.
    cr.set_source_rgb(*ink)
    cr.rectangle(x + px, y, w - 2 * px, h)
    cr.rectangle(x, y + px, w, h - 2 * px)
    cr.rectangle(x + px, y + h, 2 * px, 2 * px)                # tail
    cr.fill()
    cr.set_source_rgb(1, 1, 1)
    cr.rectangle(x + px, y + px, w - 2 * px, h - 2 * px)
    cr.rectangle(x + 2 * px, y + h - px, px, 2 * px)
    cr.fill()

    cr.set_antialias(cairo.ANTIALIAS_DEFAULT)
    cr.set_source_rgb(*ink)
    cr.move_to(x + pad - ext.x_bearing, y + pad - ext.y_bearing)
    cr.show_text(text)
    cr.restore()
