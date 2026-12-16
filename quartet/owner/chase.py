# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
import math

class Chase:

    def __init__(self, reach=75, cooldown=0.8, min_spacing=0, lead_seconds=0, range_band=False):
        self.range_band = range_band
        (self.reach, self.cooldown) = (reach, cooldown)
        self.facing = None
        self.face_since = 0
        self.last_attack = -math.inf
        self.walk_anchor = None
        self.previous_position = None
        self.previous_mob = None
        (self.min_spacing, self.lead_seconds) = (min_spacing, lead_seconds)
        self.lead_active = False

    def step(self, now, player_x, mob_x, bounds=None):
        if not all((math.isfinite(x) for x in (now, player_x, mob_x))):
            raise ValueError('Nonfinite chase input.')
        dx = mob_x - player_x
        sign = 1 if dx >= 0 else -1
        direction = 'Right' if sign > 0 else 'Left'
        mob_velocity = player_velocity = 0
        if self.previous_mob:
            dt = now - self.previous_mob[0]
            if 0.01 <= dt <= 0.5:
                mob_velocity = max(-180, min(180, (mob_x - self.previous_mob[1]) / dt))
        if self.previous_position:
            dt = now - self.previous_position[0]
            if 0.01 <= dt <= 0.5:
                player_velocity = max(-250, min(250, (player_x - self.previous_position[1]) / dt))
        (self.previous_mob, self.previous_position) = ((now, mob_x), (now, player_x))
        away = mob_velocity * sign
        closing = max(0, (player_velocity - mob_velocity) * sign)
        if getattr(self, 'spacing_move', None):
            step = -12 if self.spacing_move == 'Left' else 12
            if abs(dx) >= self.min_spacing + (0 if self.range_band else 14) or now >= self.spacing_until or (bounds is not None and (not bounds[0] <= player_x + step <= bounds[1])):
                self.spacing_move = None
                self.facing = None
            else:
                return dict(state='spacing', move=self.spacing_move, attack=False)
        if self.min_spacing and abs(dx) < self.min_spacing and (now >= getattr(self, 'spacing_retry_at', 0)):
            goal = player_x - sign * self.min_spacing
            if bounds is None or bounds[0] <= goal <= bounds[1]:
                self.walk_anchor = None
                self.spacing_move = 'Left' if sign > 0 else 'Right'
                self.spacing_until = now + 0.32
                self.spacing_retry_at = now + 0.7
                self.facing = None
                return dict(state='spacing', move=self.spacing_move, attack=False)
        if self.range_band and abs(dx) < self.min_spacing:
            return dict(state='too_close', move=None, attack=False)
        if abs(dx) > self.reach:
            self.lead_active = True
        if away < -20:
            self.pursuit_range = None
        if self.lead_seconds and away > 20 and self.lead_active and (getattr(self, 'pursuit_range', None) is None):
            self.pursuit_range = max(self.min_spacing + 12, self.reach - min(25, away * self.lead_seconds + 8))
        approach_range = self.reach if self.range_band else getattr(self, 'pursuit_range', None) or self.reach
        if abs(dx) > approach_range:
            if getattr(self, 'pursuit_range', None) is None and abs(dx) <= self.reach + min(25, closing * 0.12):
                self.walk_anchor = None
                return dict(state='brake', move=None, attack=False)
            if self.walk_anchor is None or abs(player_x - self.walk_anchor[1]) >= 5:
                self.walk_anchor = (now, player_x)
            if now - self.walk_anchor[0] > 2:
                raise RuntimeError('Walking made no progress for two seconds.')
            if self.facing != direction:
                (self.facing, self.face_since) = (direction, now)
            return dict(state='approach', move=direction, attack=False)
        self.walk_anchor = None
        self.lead_active = False
        self.pursuit_range = None
        if self.facing != direction and (self.facing is None or abs(dx) > 0.5):
            (self.facing, self.face_since) = (direction, now)
            return dict(state='face', move=direction, attack=False)
        if now - self.face_since < 0.12:
            return dict(state='face', move=direction, attack=False)
        attack = now - self.last_attack >= self.cooldown
        if attack:
            self.last_attack = now
        return dict(state='attack' if attack else 'ready', move=None, attack=attack)
