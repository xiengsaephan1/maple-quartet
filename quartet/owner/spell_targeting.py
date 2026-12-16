# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
"""Spell target search geometry, based on NiaMeowDB targeting formulas.
https://meowdb.com/msclassic/formulas/targeting
Magic Claw uses a controller envelope, not a claim about exact client collision.
Mob coordinates are anchors; actual monster collision rectangles can extend reach.
This changes controller eligibility, never the client skill hitbox.
"""
import math

def spell_in_range(player, mob, shape, reach=None, min_reach=50):
    if shape not in ('Magic Claw', 'Energy Bolt'):
        return False
    maximum = 350 if shape == 'Energy Bolt' else 300
    maximum = min(maximum, maximum if reach is None else reach)
    dx = abs(mob['a']['x'] - player['x'])
    minimum = max(0, min_reach) if shape == 'Magic Claw' else max(50, min_reach)
    if not minimum <= dx <= maximum:
        return False
    if shape == 'Magic Claw':
        dy = mob['a']['y'] - player['y']
        if abs(dy) <= 12:
            return True
        band = 50 + 20 * max(0, min(math.floor((dx - 50) / 20), 12))
        half = math.floor(band / 4)
        return -28 - half <= dy <= -28 + half
    band = 50 + 20 * min(math.floor((dx - 50) / 20), math.ceil((maximum - 50) / 20) - 1)
    half = math.floor(band / 4)
    dy = mob['a']['y'] - player['y']
    return -28 - half <= dy <= -28 + half

def spell_cast_spacing(player, mob, shape, reach, min_reach=50):
    """Nearest horizontal band that contains the target's vertical anchor."""
    maximum = min(reach, 350 if shape == 'Energy Bolt' else 300)
    if shape == 'Magic Claw':
        if abs(mob['a']['y'] - player['y']) <= 12:
            return min_reach
        for distance in range(max(20, math.ceil(min_reach)), math.floor(maximum) + 1):
            if spell_in_range(player, dict(a=dict(x=player['x'] + distance, y=mob['a']['y'])), shape, maximum, min_reach):
                return distance
        return None
    height = abs(mob['a']['y'] - player['y'] + 28)
    for band in range(50, int(maximum), 20):
        if math.floor(band / 4) >= height:
            minimum = max(float(band), min_reach)
            if minimum <= maximum:
                return minimum
    return None
from .chase import Chase

class SpellChase(Chase):
    """Continuous approach/spacing, with no timed backoff or periodic facing taps."""

    def step(self, now, player_x, mob_x, bounds=None):
        if not all((math.isfinite(v) for v in (now, player_x, mob_x))):
            raise ValueError('Nonfinite spell pursuit input.')
        dx = mob_x - player_x
        distance = abs(dx)
        direction = 'Right' if dx >= 0 else 'Left'
        away = 'Left' if dx >= 0 else 'Right'
        if distance < self.min_spacing:
            self.spell_backing = True
        goal = min(self.reach, self.min_spacing + 20)
        if getattr(self, 'spell_backing', False) and distance >= goal:
            self.spell_backing = False
        moving = None
        if getattr(self, 'spell_backing', False):
            moving = away
        elif distance > self.reach:
            moving = direction
        if moving:
            step = -8 if moving == 'Left' else 8
            if bounds is not None and (not bounds[0] <= player_x + step <= bounds[1]):
                if distance < self.min_spacing or distance > self.reach:
                    raise RuntimeError('No casting position inside this platform; replan.')
                self.spell_backing = False
            else:
                if self.walk_anchor is None or abs(player_x - self.walk_anchor[1]) >= 5:
                    self.walk_anchor = (now, player_x)
                if now - self.walk_anchor[0] > 2:
                    raise RuntimeError('Walking made no progress for two seconds.')
                if self.facing != moving:
                    (self.facing, self.face_since) = (moving, now)
                return dict(state='spacing' if moving == away else 'approach', move=moving, attack=False)
        self.walk_anchor = None
        if self.facing != direction:
            (self.facing, self.face_since) = (direction, now)
            return dict(state='face', move=direction, attack=False)
        if now - self.face_since < 0.12:
            return dict(state='face', move=direction, attack=False)
        attack = now - self.last_attack >= self.cooldown
        if attack:
            self.last_attack = now
        return dict(state='attack' if attack else 'ready', move=None, attack=attack)

def casting_position(player, mob, floors, shape, reach, min_reach):
    """Nearest legal casting point on the current connected walking surface."""
    maximum = min(reach, 350 if shape == 'Energy Bolt' else 300)
    candidates = []
    mx = mob['a']['x']
    for floor in floors:
        (x1, x2) = (floor['x1'], floor['x2'])
        if x1 == x2:
            continue
        lo = max(min(x1, x2) + 6, mx - maximum)
        hi = min(max(x1, x2) - 6, mx + maximum)
        if lo > hi:
            continue
        samples = [lo, hi, max(lo, min(hi, player['x']))]
        samples.extend(range(math.ceil(lo), math.floor(hi) + 1, 6))
        for x in samples:
            y = floor['y1'] + (x - x1) * (floor['y2'] - floor['y1']) / (x2 - x1)
            point = dict(x=x, y=y)
            if spell_in_range(point, mob, shape, maximum, min_reach):
                interior = all((spell_in_range(dict(x=x, y=y + offset), mob, shape, maximum - 15, min_reach + 15) for offset in (-6, 0, 6)))
                candidates.append((0 if interior else 1, abs(x - player['x']), x, y))
    if not candidates:
        return None
    best = min(candidates)
    return (best[2], best[3])

class CastProgress:
    """Repeated inputs without confirmed HP change are not evidence of a hit."""

    def __init__(self):
        self.hp = None
        self.since = None
        self.casts = 0

    def observe(self, hp, now):
        if hp is None or not 0 < hp <= 100:
            return False
        if self.hp is None or hp != self.hp:
            self.hp = hp
            self.since = now
            self.casts = 0
        return self.casts >= 3 and now - self.since >= 3.5

    def sent(self):
        self.casts += 1
