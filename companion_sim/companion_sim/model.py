"""Pure-Python state of the companion: no ROS, no GTK.

Keeping the "simulation" separate from ROS and from drawing makes each
piece easy to read and easy to test on its own.

Conventions (same as turtlesim):
  * the world is a rectangle of width x height meters (11 x 11 by default)
  * (0, 0) is the bottom-left corner, x grows right, y grows up
  * theta is the heading in radians, 0 = facing +x, counter-clockwise positive
  * (x, y) is the center of the companion
"""

import math
import random
from dataclasses import dataclass, field

WORLD_SIZE = 11.0          # meters, like turtlesim
BODY_RADIUS = 0.6          # meters
CMD_TIMEOUT = 1.0          # seconds without cmd_vel -> stop (like turtlesim)
ATTACK_TIME = 0.35         # seconds of the slowest sword swing
MIN_ATTACK_TIME = 0.05     # seconds of the fastest sword swing
ATTACK_FILL = 0.8          # a swing lasts this fraction of the call interval
COMBO_RESET = 1.0          # seconds without an attack call -> combo over
EMOTE_TIME = 3.0           # seconds an emote floats after a mood change
MOODS = ('happy', 'sad', 'sleepy', 'surprised')

# go-to controller
GOTO_TOLERANCE = 0.05      # meters: close enough counts as arrived
MAX_TURN_RATE = 6.0        # rad/s

# dash
DASH_DISTANCE = 4.0        # meters, when the request says 0
DASH_TIME = 0.22           # seconds the dash itself takes
DASH_COOLDOWN = 1.0        # seconds from one dash to the next
GHOST_LIFE = 0.4           # seconds an afterimage stays visible
GHOST_EVERY = 0.012        # seconds between afterimages (~every frame)
SPEED_LINES_AFTER = 0.12   # seconds speed lines linger after landing
IMPACT_TIME = 0.3          # seconds the landing shockwave lasts

# spawn: a beam of light strikes down, then the companion materializes
BEAM_FALL = 0.3            # seconds for the beam to reach the ground
MATERIALIZE_TIME = 0.55    # seconds to build the body from the feet up
SPAWN_TIME = 1.4           # seconds until the whole effect has faded

# leap: a jump through the air to a point, landing with a ground-breaking strike
LEAP_MIN, LEAP_MAX = 0.5, 12.0   # meters: closer, just walk; farther, out of reach
LEAP_CROUCH = 0.1          # seconds crouching before takeoff
LEAP_COOLDOWN = 1.2        # seconds from one leap to the next
LEAP_PLUNGE = 0.6          # of the flight: from here the sword drives down
LANDING_SQUASH = 0.12      # seconds crouched after landing
CRACK_LIFE = 1.8           # seconds the ground cracks stay
CRACK_GROW = 0.15          # seconds for the cracks to spread out
GROUND_TILT = 0.5          # the ground seen at an angle: depth is squashed


def leap_flight_time(distance: float) -> float:
    """Seconds in the air: longer leaps take a little longer."""
    return min(max(0.45 + 0.05 * distance, 0.5), 1.0)


def leap_apex(distance: float) -> float:
    """Meters above the ground at the top of the arc."""
    return 0.8 + 0.25 * distance


# sword joint: 0 = pointing up (guard), positive = swung forward and down
SWORD_LOWER, SWORD_UPPER = -1.0, 1.9   # rad, joint limits
SWORD_MAX_VELOCITY = 60.0  # rad/s
SWORD_MAX_ACCELERATION = 1500.0   # rad/s^2
SWORD_REST = 0.0           # rad: guard, where it goes when nothing drives it
SWORD_WINDUP = -0.8        # rad: raised back, before a down-cut
SWORD_STRIKE = 1.8         # rad: down in front, the end of a down-cut
SWORD_CHARGE = 1.57        # rad: pointing forward, while dashing
SWORD_RELAX_SPEED = 5.0    # rad/s: back to guard calmly, no swoosh
SWOOSH_SPEED = 12.0        # rad/s: a sword faster than this leaves a swoosh
SWOOSH_LIFE = 0.12         # seconds a swoosh stays visible
WINDUP_PART = 0.35         # of a down-cut: the wind-up, then the strike
STRIKE_PART = 0.7          # of a swing: the sword arrives, then holds
HOST_TIMEOUT = 1.0         # seconds a host command keeps control of the sword


@dataclass
class Particle:
    """One bit of dust, spark, mote or rock, in world meters."""
    kind: str                # 'dust', 'spark', 'mote' or 'rock'
    x: float
    y: float
    vx: float
    vy: float
    born: float
    life: float
    size: float              # in sprite pixels
    floor: float = -math.inf  # rocks bounce on this height (world y)

    def age(self, now: float) -> float:
        return (now - self.born) / self.life       # 0 = new, 1 = gone


@dataclass
class SwordJoint:
    """One revolute joint driven like a hobby servo.

    You give it a target angle; it gets there as fast as its velocity and
    acceleration limits allow, braking so it stops on the target. The
    position therefore lags the command, like real hardware. A move can
    also be given a lower top speed (servos call it "profile velocity").
    """
    position: float = SWORD_REST
    velocity: float = 0.0
    target: float = SWORD_REST
    lower: float = SWORD_LOWER
    upper: float = SWORD_UPPER
    max_velocity: float = SWORD_MAX_VELOCITY
    max_acceleration: float = SWORD_MAX_ACCELERATION
    move_velocity: float = math.inf     # top speed of the current move
    history: list = field(default_factory=list)   # (time, position, velocity)

    def within_limits(self, angle: float) -> bool:
        return self.lower <= angle <= self.upper

    def set_target(self, angle: float, velocity: float = math.inf) -> bool:
        """Move toward `angle` (rad), at most `velocity` rad/s.

        Returns False, and ignores the command, outside the joint limits.
        """
        if not self.within_limits(angle) or velocity <= 0:
            return False
        self.target, self.move_velocity = angle, velocity
        return True

    def step(self, dt: float, now: float) -> None:
        error = self.target - self.position
        top = min(self.max_velocity, self.move_velocity)
        a = self.max_acceleration
        # The fastest speed from which we can still brake to a stop on the
        # target: v^2 = 2 a d. Accelerate toward it, within the limits.
        wanted = math.copysign(min(top, math.sqrt(2 * a * abs(error))), error)
        self.velocity += min(max(wanted - self.velocity, -a * dt), a * dt)
        move = self.velocity * dt
        if error and move / error >= 1.0:       # would pass the target
            self.position, self.velocity = self.target, 0.0
        else:
            self.position += move
        self.history.append((now, self.position, self.velocity))
        self.history = [h for h in self.history if now - h[0] <= SWOOSH_LIFE]

    def hold(self) -> None:
        """Stop where it is, now (after a reset or teleport)."""
        self.target, self.velocity, self.move_velocity = self.position, 0.0, math.inf
        self.history.clear()


@dataclass
class Companion:
    width: float = WORLD_SIZE
    height: float = WORLD_SIZE
    radius: float = BODY_RADIUS

    x: float = WORLD_SIZE / 2
    y: float = WORLD_SIZE / 2
    theta: float = 0.0

    # where reset() puts it; None = center of the world
    spawn_x: float | None = None
    spawn_y: float | None = None
    spawn_theta: float = 0.0

    # current velocity command
    linear: float = 0.0
    angular: float = 0.0
    last_cmd_time: float = -math.inf

    mood: str = 'happy'
    mood_since: float = -math.inf
    speech: str = ''
    speech_until: float = 0.0
    attack_until: float = 0.0
    attack_time: float = ATTACK_TIME     # duration of the current swing
    attack_rate: float = 0.0             # measured service calls per second
    combo: int = 0                       # attack calls in a row
    last_attack_call: float = -math.inf

    # dash: where from/to, when, and the leftovers it draws
    dash_from: tuple = (0.0, 0.0)
    dash_to: tuple = (0.0, 0.0)
    dash_start: float = -math.inf
    dash_active: bool = False
    cooldown_until: float = -math.inf
    spawn_start: float = -math.inf   # when the last beam-in started
    spawn_landed: bool = True
    trail: list = field(default_factory=list)       # (x, y, time, facing, sword)
    # leap: where from/to, when, how long and how high
    leap_from: tuple = (0.0, 0.0)
    leap_to: tuple = (0.0, 0.0)
    leap_start: float = -math.inf
    leap_time: float = 0.0               # flight only, without the crouch
    leap_apex: float = 0.0
    leap_active: bool = False
    leap_took_off: bool = False
    leap_landed_at: float = -math.inf
    leap_cooldown_until: float = -math.inf
    # landing marks: shockwave rings (x, y, born, size, life) and ground
    # cracks (x, feet y, born, [polyline of (across, depth) offsets in m])
    impacts: list = field(default_factory=list)
    cracks: list = field(default_factory=list)
    particles: list = field(default_factory=list)   # Particle
    sword: SwordJoint = field(default_factory=SwordJoint)
    host_until: float = -math.inf    # a host (device port) drives the sword
    sword_held: bool = False         # host gone: hold still until we act

    # animation helpers
    facing: int = 1                  # +1 = right, -1 = left (sprite mirror)
    walk_phase: float = 0.0          # meters walked, drives the walk cycle
    next_blink: float = field(default_factory=lambda: random.uniform(2.0, 5.0))
    blink_until: float = 0.0

    # ---- inputs -----------------------------------------------------------

    def set_velocity(self, linear: float, angular: float, now: float) -> None:
        self.linear = linear
        self.angular = angular
        self.last_cmd_time = now

    def set_mood(self, mood: str, now: float = 0.0) -> bool:
        """Return False (and keep the old mood) if the mood is unknown."""
        mood = mood.strip().lower()
        if mood not in MOODS:
            return False
        self.mood = mood
        self.mood_since = now
        return True

    def say(self, text: str, now: float, duration: float = 3.0) -> None:
        self.speech = text
        self.speech_until = now + duration

    def attack(self, now: float) -> bool:
        """Start a sword swing; the faster the calls come, the faster it is.

        We measure how often attack() is called (a smoothed frequency, in Hz)
        and make each swing last ATTACK_FILL of the time between calls, so
        the sword keeps up with the caller. A new call always starts a new
        swing, even in the middle of one: that is a combo.

        The swing itself is a short program for the sword joint (see
        _drive_sword): odd calls cut down, even calls cut back up.
        Returns False, and does nothing, while a host drives the sword.
        """
        if self.is_host_controlled(now):
            return False
        self.sword_held = False
        gap = now - self.last_attack_call
        self.last_attack_call = now
        if gap > COMBO_RESET:
            self.combo, self.attack_rate = 1, 0.0
        else:
            self.combo += 1
            rate = 1.0 / max(gap, 1e-3)
            # Exponential moving average: smooths out jittery call timing.
            self.attack_rate = rate if self.combo == 2 else (
                0.5 * self.attack_rate + 0.5 * rate)

        if self.attack_rate > 0:
            duration = ATTACK_FILL / self.attack_rate
        else:
            duration = ATTACK_TIME
        self.attack_time = min(max(duration, MIN_ATTACK_TIME), ATTACK_TIME)
        self.attack_until = now + self.attack_time
        return True

    def host_sword(self, angle: float, now: float, velocity: float = math.inf) -> bool:
        """A command from outside (the device port): drive the sword joint.

        The host keeps control while its commands keep coming (each one
        lasts HOST_TIMEOUT). If they stop, the sword holds where it is,
        like a servo whose link went quiet, until the companion's own next
        move. Returns False for a target outside the joint limits.
        """
        if not self.sword.set_target(angle, velocity):
            return False
        self.host_until = now + HOST_TIMEOUT
        self.sword_held = True
        self.attack_until = 0.0                # a host command ends any swing
        return True

    def is_host_controlled(self, now: float) -> bool:
        return now < self.host_until

    def dash(self, distance: float, now: float) -> tuple:
        """Burst forward along the heading. Returns (ok, distance, message).

        The dash is cut short by walls, refused during the cooldown, and
        refused when a wall is right in front.
        """
        if self.is_materializing(now):
            return False, 0.0, 'Still materializing!'
        if self.leap_active:
            return False, 0.0, "Can't dash in mid-air!"
        if now < self.cooldown_until:
            left = self.cooldown_until - now
            return False, 0.0, f'Dash is on cooldown ({left:.1f} s left)'
        if distance <= 0:
            distance = DASH_DISTANCE
        ux, uy = math.cos(self.theta), math.sin(self.theta)
        reach = min(distance, self._room_ahead(ux, uy))
        if reach < 0.05:
            return False, 0.0, 'A wall is in the way!'

        self.dash_from = (self.x, self.y)
        self.dash_to = (self.x + ux * reach, self.y + uy * reach)
        self.dash_start = now
        self.dash_active = True
        self.cooldown_until = now + DASH_COOLDOWN
        if not self.is_host_controlled(now):
            self.sword_held = False
        if abs(ux) > 0.2:
            self.facing = 1 if ux > 0 else -1
        self.trail.clear()
        self._puff(self.x, self.y, -ux, -uy, now, count=12)
        return True, reach, f'Dash! {reach:.2f} m'

    def leap(self, x: float, y: float, now: float) -> tuple:
        """Jump to (x, y). Returns (ok, distance, flight time, message).

        A short crouch, a ballistic arc (higher for longer leaps) with the
        sword raised, a plunging strike just before touchdown, then the
        ground breaks: cracks, flying rocks, dust and a shockwave.
        """
        if self.is_materializing(now):
            return False, 0.0, 0.0, 'Still materializing!'
        if self.leap_active or self.dash_active:
            return False, 0.0, 0.0, 'Already on the move!'
        if now < self.leap_cooldown_until:
            left = self.leap_cooldown_until - now
            return False, 0.0, 0.0, f'Leap is on cooldown ({left:.1f} s left)'
        if not self.contains(x, y):
            return False, 0.0, 0.0, f'({x:.2f}, {y:.2f}) is outside the world'
        distance = math.hypot(x - self.x, y - self.y)
        if distance < LEAP_MIN:
            return False, 0.0, 0.0, 'Too close to leap: just walk there'
        if distance > LEAP_MAX:
            return False, 0.0, 0.0, f'Too far to leap (at most {LEAP_MAX:.0f} m)'

        self.set_velocity(0.0, 0.0, now)
        self.leap_from, self.leap_to = (self.x, self.y), (x, y)
        self.leap_start = now
        self.leap_time = leap_flight_time(distance)
        self.leap_apex = leap_apex(distance)
        self.leap_active, self.leap_took_off = True, False
        self.leap_cooldown_until = now + LEAP_CROUCH + self.leap_time + LEAP_COOLDOWN
        self.theta = math.atan2(y - self.y, x - self.x)
        if abs(x - self.x) > 1e-6:
            self.facing = 1 if x > self.x else -1
        if not self.is_host_controlled(now):
            self.sword_held = False
        flight = LEAP_CROUCH + self.leap_time
        return True, distance, flight, f'Leap! {distance:.2f} m'

    def leap_progress(self, now: float) -> float:
        """0.0 at takeoff, 1.0 at touchdown (0.0 while crouching)."""
        t = now - self.leap_start - LEAP_CROUCH
        return min(max(t / self.leap_time, 0.0), 1.0) if self.leap_time else 0.0

    def altitude(self, now: float) -> float:
        """Meters above the ground (only while leaping)."""
        if not self.leap_active:
            return 0.0
        p = self.leap_progress(now)
        return self.leap_apex * 4 * p * (1 - p)      # a parabola

    def is_crouching(self, now: float) -> bool:
        """Gathering for the jump, or absorbing the landing."""
        before = self.leap_active and now - self.leap_start < LEAP_CROUCH
        return before or now - self.leap_landed_at < LANDING_SQUASH

    def _room_ahead(self, ux: float, uy: float) -> float:
        """How far we can go along (ux, uy) before the body hits a wall."""
        room = math.inf
        r = self.radius
        for pos, u, size in ((self.x, ux, self.width), (self.y, uy, self.height)):
            if u > 1e-9:
                room = min(room, (size - r - pos) / u)
            elif u < -1e-9:
                room = min(room, (r - pos) / u)
        return max(room, 0.0)

    def _puff(self, x, y, dx, dy, now, count):
        """Dust kicked up at the feet, mostly in direction (dx, dy)."""
        k = self.radius / BODY_RADIUS           # effects scale with the body
        feet = y - self.radius * 0.8
        for _ in range(count):
            speed = random.uniform(0.8, 2.5) * k
            spread = random.uniform(-0.6, 0.6)
            self.particles.append(Particle(
                'dust', x + random.uniform(-0.2, 0.2) * k, feet,
                (dx + spread) * speed, abs(dy) * speed + random.uniform(0.2, 1.0) * k,
                now, random.uniform(0.45, 0.8), random.uniform(2.0, 3.5)))

    def _impact(self, now):
        ux, uy = math.cos(self.theta), math.sin(self.theta)
        k = self.radius / BODY_RADIUS
        for _ in range(18):
            # sparks fly forward in a 160 degree fan
            a = math.atan2(uy, ux) + random.uniform(-1.4, 1.4)
            speed = random.uniform(4.0, 8.0) * k
            self.particles.append(Particle(
                'spark', self.x + ux * self.radius * 0.8, self.y,
                math.cos(a) * speed, math.sin(a) * speed,
                now, random.uniform(0.3, 0.5), random.uniform(1.5, 2.5)))
        self._puff(self.x, self.y, 1.0, 0.0, now, count=6)
        self._puff(self.x, self.y, -1.0, 0.0, now, count=6)

    def _ground_break(self, now):
        """The leap lands: the ground cracks and throws up rocks and dust."""
        k = self.radius / BODY_RADIUS
        feet = self.y - self.radius * 0.85
        cracks = []
        n = 9
        for i in range(n):
            a = 2 * math.pi * (i + random.uniform(-0.3, 0.3)) / n
            r = 0.2 * k
            pts = [(math.cos(a) * r, math.sin(a) * r)]
            for _ in range(random.randint(5, 8)):           # short, jagged steps
                a += random.uniform(-0.8, 0.8)
                r = random.uniform(0.12, 0.28) * k
                x, z = pts[-1]
                pts.append((x + math.cos(a) * r, z + math.sin(a) * r))
            cracks.append(pts)
            if random.random() < 0.6:                       # sometimes it forks
                x, z = pts[len(pts) // 2]
                b = a + random.choice((-1, 1)) * random.uniform(0.6, 1.1)
                fork = [(x, z)]
                for _ in range(2):
                    b += random.uniform(-0.5, 0.5)
                    r = random.uniform(0.12, 0.25) * k
                    fork.append((fork[-1][0] + math.cos(b) * r, fork[-1][1] + math.sin(b) * r))
                cracks.append(fork)
        self.cracks.append((self.x, feet, now, cracks))
        for i in range(16):                                 # chunks of ground,
            side = 1 if i % 2 else -1                       # thrown out both ways
            a = math.pi / 2 - side * random.uniform(0.35, 1.2)
            speed = random.uniform(3.5, 7.0) * k
            self.particles.append(Particle(
                'rock', self.x + random.uniform(-0.35, 0.35) * k, feet,
                math.cos(a) * speed, math.sin(a) * speed,
                now, random.uniform(1.0, 1.4), random.uniform(1.0, 2.2),
                floor=feet + random.uniform(-0.15, 0.15) * k))
        for _ in range(10):
            a = math.pi / 2 + random.uniform(-1.4, 1.4)
            speed = random.uniform(4.0, 7.5) * k
            self.particles.append(Particle(
                'spark', self.x, feet, math.cos(a) * speed, math.sin(a) * speed,
                now, random.uniform(0.25, 0.45), random.uniform(1.2, 2.0)))
        self._puff(self.x, self.y, 1.0, 0.0, now, count=10)
        self._puff(self.x, self.y, -1.0, 0.0, now, count=10)
        self.impacts.append((self.x, self.y, now, 1.8, 0.5))

    def beam_in(self, now: float) -> None:
        """Start the spawn effect at the current position (after reset())."""
        self.spawn_start = now
        self.spawn_landed = False
        self.set_velocity(0.0, 0.0, now)

    def _beam_landed(self, now):
        """The beam hits the ground: sparks fly up, motes rise along it."""
        k = self.radius / BODY_RADIUS
        feet = self.y - self.radius * 0.85
        for _ in range(16):
            a = math.pi / 2 + random.uniform(-1.1, 1.1)       # upward fan
            speed = random.uniform(3.0, 6.5) * k
            self.particles.append(Particle(
                'spark', self.x + random.uniform(-0.15, 0.15) * k, feet,
                math.cos(a) * speed, math.sin(a) * speed,
                now, random.uniform(0.3, 0.55), random.uniform(1.2, 2.2)))
        for _ in range(18):
            # born a little later each: a stream of light rising for ~0.8 s
            self.particles.append(Particle(
                'mote', self.x + random.uniform(-0.45, 0.45) * k,
                feet + random.uniform(0.0, 1.2) * k,
                random.uniform(-0.15, 0.15) * k, random.uniform(0.8, 2.0) * k,
                now + random.uniform(0.0, 0.8), random.uniform(0.5, 0.9),
                random.uniform(1.0, 1.8)))
        self._puff(self.x, self.y, 1.0, 0.0, now, count=5)
        self._puff(self.x, self.y, -1.0, 0.0, now, count=5)

    def resize(self, width: float, height: float) -> None:
        self.width, self.height = width, height
        self._clamp()

    def set_spawn(self, x=None, y=None, theta: float = 0.0) -> None:
        """Where reset() puts the companion; None means the world's center."""
        self.spawn_x, self.spawn_y, self.spawn_theta = x, y, theta

    def spawn_pose(self) -> tuple:
        x = self.width / 2 if self.spawn_x is None else self.spawn_x
        y = self.height / 2 if self.spawn_y is None else self.spawn_y
        return x, y, self.spawn_theta

    def contains(self, x: float, y: float) -> bool:
        """True if the whole body fits at (x, y)."""
        r = self.radius
        return r <= x <= self.width - r and r <= y <= self.height - r

    def reset(self) -> None:
        """Back to the spawn pose (clamped inside the world), calm and quiet."""
        self.x, self.y, self.theta = self.spawn_pose()
        self._clamp()
        self.dash_active = False
        self.leap_active = False
        self.trail.clear()
        self.particles.clear()
        self.impacts.clear()
        self.cracks.clear()
        self.sword.position = SWORD_REST
        self.sword.hold()
        self.attack_until = 0.0
        self.host_until = -math.inf
        self.sword_held = False
        self.linear = self.angular = 0.0
        self.mood = 'happy'
        self.mood_since = -math.inf
        self.speech = ''

    # ---- go-to controller ----------------------------------------------------

    def steer_to(self, gx: float, gy: float, speed: float, now: float) -> float:
        """Set a velocity command that drives toward (gx, gy).

        A simple "turn toward it, then walk" controller, the same idea as the
        turtlesim go-to-goal tutorial:
          * angular speed is proportional to the heading error
          * forward speed is capped by `speed`, slows down near the goal and
            drops to zero while facing away (so it turns on the spot first)
        Returns the distance still to go; stops once within GOTO_TOLERANCE.
        """
        dx, dy = gx - self.x, gy - self.y
        dist = math.hypot(dx, dy)
        if dist < GOTO_TOLERANCE:
            self.set_velocity(0.0, 0.0, now)
            return dist
        error = math.atan2(dy, dx) - self.theta
        error = math.atan2(math.sin(error), math.cos(error))   # wrap to +-pi
        angular = max(-MAX_TURN_RATE, min(MAX_TURN_RATE, 8.0 * error))
        linear = min(speed, 3.0 * dist) * max(0.0, math.cos(error)) ** 4
        self.set_velocity(linear, angular, now)
        return dist

    # ---- simulation -------------------------------------------------------

    def step(self, dt: float, now: float) -> bool:
        """Advance the simulation by dt seconds.

        Returns True if the companion bumped into a wall during this step.
        """
        if now - self.last_cmd_time > CMD_TIMEOUT:
            self.linear = self.angular = 0.0

        bumped = False
        dx = dy = 0.0
        if not self.spawn_landed and now >= self.spawn_start + BEAM_FALL:
            self.spawn_landed = True
            self._beam_landed(now)
        if self.is_materializing(now):
            pass                                  # frozen until fully formed
        elif self.dash_active:
            self._step_dash(now)
        elif self.leap_active:
            self._step_leap(now)
        else:
            # Unicycle model: rotate, then move forward along the heading.
            self.theta += self.angular * dt
            self.theta = math.atan2(math.sin(self.theta), math.cos(self.theta))
            dx = self.linear * math.cos(self.theta) * dt
            dy = self.linear * math.sin(self.theta) * dt
            self.x += dx
            self.y += dy
            bumped = self._clamp()
        self._drive_sword(now)
        self.sword.step(dt, now)
        self._step_effects(dt, now)

        # Look where we're going. Keep the old side when standing still or
        # moving (nearly) straight up/down.
        if self.is_moving():
            heading_x = math.cos(self.theta) * (-1 if self.linear < 0 else 1)
            if abs(heading_x) > 0.2:
                self.facing = 1 if heading_x > 0 else -1
        self.walk_phase += math.hypot(dx, dy)

        if now >= self.next_blink:
            self.blink_until = now + 0.15
            self.next_blink = now + random.uniform(2.0, 5.0)
        if self.speech and now >= self.speech_until:
            self.speech = ''
        return bumped

    def _step_dash(self, now):
        p = min((now - self.dash_start) / DASH_TIME, 1.0)
        e = 1.0 - (1.0 - p) ** 3                  # ease-out: fast, then settle
        (x0, y0), (x1, y1) = self.dash_from, self.dash_to
        self.x, self.y = x0 + (x1 - x0) * e, y0 + (y1 - y0) * e
        if not self.trail or now - self.trail[-1][2] >= GHOST_EVERY:
            self.trail.append((self.x, self.y, now, self.facing,
                               self.sword.position))
        if p >= 1.0:
            self.x, self.y = x1, y1
            self.dash_active = False              # landed
            self._impact(now)
            self.impacts.append((self.x, self.y, now, 1.0, IMPACT_TIME))

    def _step_leap(self, now):
        if now - self.leap_start < LEAP_CROUCH:
            return                                # gathering for the jump
        if not self.leap_took_off:
            self.leap_took_off = True
            ux, uy = math.cos(self.theta), math.sin(self.theta)
            self._puff(self.x, self.y, -ux, 0.0, now, count=10)
        p = self.leap_progress(now)
        (x0, y0), (x1, y1) = self.leap_from, self.leap_to
        self.x, self.y = x0 + (x1 - x0) * p, y0 + (y1 - y0) * p
        # afterimages along the arc, where the body really is (in the air)
        if not self.trail or now - self.trail[-1][2] >= 3 * GHOST_EVERY:
            self.trail.append((self.x, self.y + self.altitude(now), now,
                               self.facing, self.sword.position))
        if p >= 1.0:
            self.x, self.y = x1, y1
            self.leap_active = False
            self.leap_landed_at = now
            self._ground_break(now)

    def _drive_sword(self, now):
        """Give the sword joint its target for this moment.

        Swings are planned in time: each phase asks for just the speed that
        gets the sword there by the end of the phase. When that is more than
        the joint can do, it simply arrives late: fast combos are limited by
        the "hardware", not by the animation.
        """
        sword = self.sword
        if self.is_host_controlled(now) or self.sword_held:
            return                                # the host's target stands
        if self.is_attacking(now):
            p = self.attack_progress(now)
            if self.combo % 2 == 1 and p < WINDUP_PART:
                target, phase_end = SWORD_WINDUP, WINDUP_PART
            elif self.combo % 2 == 1:
                target, phase_end = SWORD_STRIKE, STRIKE_PART
            else:
                target, phase_end = SWORD_WINDUP, STRIKE_PART   # up-cut
            left = (phase_end - p) * self.attack_time
            speed = abs(target - sword.position) / left if left > 1e-3 else math.inf
            sword.set_target(target, max(speed, SWORD_RELAX_SPEED))
        elif self.leap_active:
            # Raised on the way up, then a plunging strike that lands with us.
            p = self.leap_progress(now)
            if p < LEAP_PLUNGE:
                sword.set_target(SWORD_WINDUP, 8.0)
            else:
                left = (1.0 - p) * self.leap_time
                speed = abs(SWORD_STRIKE - sword.position) / left if left > 1e-3 else math.inf
                sword.set_target(SWORD_STRIKE, max(speed, SWORD_RELAX_SPEED))
        elif self.dash_active:
            sword.set_target(SWORD_CHARGE)
        else:
            sword.set_target(SWORD_REST, SWORD_RELAX_SPEED)

    def _step_effects(self, dt, now):
        self.trail = [t for t in self.trail if now - t[2] < GHOST_LIFE]
        self.impacts = [i for i in self.impacts if now - i[2] < i[4]]
        self.cracks = [c for c in self.cracks if now - c[2] < CRACK_LIFE]
        alive = []
        for pt in self.particles:
            age = pt.age(now)
            if age >= 1.0:
                continue
            if age < 0.0:                         # not born yet
                alive.append(pt)
                continue
            if pt.kind == 'mote':                 # drift up, gently swaying
                pt.x += math.sin((now - pt.born) * 9 + pt.size * 5) * 0.4 * dt
                pt.y += pt.vy * dt
                alive.append(pt)
                continue
            drag = {'spark': 0.88, 'rock': 0.99}.get(pt.kind, 0.93)
            gravity = {'spark': 9.0, 'rock': 16.0}.get(pt.kind, 0.0)
            pt.vx *= drag
            pt.vy = pt.vy * drag - gravity * dt
            pt.x += pt.vx * dt
            pt.y += pt.vy * dt
            if pt.y < pt.floor:                   # a rock hits the ground: bounce
                pt.y = pt.floor
                pt.vy = -pt.vy * 0.35 if pt.vy < -1.0 else 0.0
                pt.vx *= 0.6
            alive.append(pt)
        self.particles = alive

    def _clamp(self) -> bool:
        """Keep the whole body inside the world; True if we had to move it."""
        cx = min(max(self.x, self.radius), self.width - self.radius)
        cy = min(max(self.y, self.radius), self.height - self.radius)
        bumped = (cx, cy) != (self.x, self.y)
        self.x, self.y = cx, cy
        return bumped

    # ---- queries used by the drawing code --------------------------------

    def is_blinking(self, now: float) -> bool:
        return now < self.blink_until

    def is_attacking(self, now: float) -> bool:
        return now < self.attack_until

    def attack_progress(self, now: float) -> float:
        """0.0 at the start of the current swing, 1.0 at its end."""
        left = (self.attack_until - now) / self.attack_time
        return min(max(1.0 - left, 0.0), 1.0)

    def is_materializing(self, now: float) -> bool:
        return now < self.spawn_start + BEAM_FALL + MATERIALIZE_TIME

    def materialized(self, now: float) -> float:
        """0.0 = not there yet, 1.0 = fully formed."""
        t = (now - self.spawn_start - BEAM_FALL) / MATERIALIZE_TIME
        return min(max(t, 0.0), 1.0)

    def is_spawning(self, now: float) -> bool:
        return now - self.spawn_start < SPAWN_TIME

    def is_dashing(self, now: float) -> bool:
        return self.dash_start <= now < self.dash_start + DASH_TIME

    def dash_direction(self) -> tuple:
        (x0, y0), (x1, y1) = self.dash_from, self.dash_to
        d = math.hypot(x1 - x0, y1 - y0) or 1.0
        return (x1 - x0) / d, (y1 - y0) / d

    def effect_points(self, now: float) -> list:
        """World points that still have something drawn on them."""
        pts = [(t[0], t[1]) for t in self.trail]
        pts += [(p.x, p.y) for p in self.particles]
        if now - self.dash_start < DASH_TIME + SPEED_LINES_AFTER:
            pts.append(self.dash_from)
        if self.is_spawning(now):                 # the beam: up to the top
            pts.append((self.x, self.height))
        if self.leap_active:
            pts.append((self.x, self.y + self.altitude(now)))
        for x, feet, _, lines in self.cracks:
            pts += [(x + a, feet - d * GROUND_TILT) for line in lines for a, d in line]
        pts += [(x, y) for x, y, *_ in self.impacts]
        return pts

    def is_moving(self) -> bool:
        return abs(self.linear) > 1e-3 or abs(self.angular) > 1e-3

    def show_emote(self, now: float) -> bool:
        return self.mood == 'sleepy' or now - self.mood_since < EMOTE_TIME
