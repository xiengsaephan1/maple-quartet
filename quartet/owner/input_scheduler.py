# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
"""Latest-intent input scheduling gated by observed client animation state."""
from .bindings import ACTION_OFFSET, FRAME_OFFSET
from dataclasses import dataclass
import math
import struct

@dataclass(frozen=True)
class Animation:
    action: int
    frame: int
    remaining: int

def read_animation(reader, actor):
    action = struct.unpack('<i', reader.read(actor + ACTION_OFFSET, 4))[0]
    (frame, remaining) = struct.unpack('<ii', reader.read(actor + FRAME_OFFSET, 8))
    if action != struct.unpack('<i', reader.read(actor + ACTION_OFFSET, 4))[0]:
        return None
    if not -1 <= action <= 4096 or not -1 <= frame <= 256 or (not -10000 <= remaining <= 10000):
        return None
    return Animation(action, frame, remaining)

class InputScheduler:

    def __init__(self, backend, pause=0.1, resources=None, pet_food=None, timed_skill=None):
        self.pet_food = pet_food
        self.timed_skill = timed_skill
        (self.backend, self.pause) = (backend, pause)
        self.intent = None
        self.generation = 0
        self.target = None
        self.last_release = -math.inf
        self.waiting = False
        self.saw_action = False
        self.sent_at = 0
        self.idle_since = None
        self.idle_confirmed = False
        self.latched = False
        (self.resources, self.last_key) = (resources, None)
        self.pickup = False
        self.warrior_policy = None
        self.last_kind = None
        self.start_timeout = 1
        self.busy_until = 0
        self.combat_skill = None
        self.last_pickup_sent = False
        self.stats = dict(attack_taps=0, busy_suppressed=0, start_timeouts=0, stale_intents=0)

    def set_target(self, target):
        if target != self.target:
            self.target = target
            self.generation += 1
            self.intent = None

    def ready(self, now, animation):
        if animation is None:
            self.idle_since = None
            self.idle_confirmed = False
            return False
        if animation.action != -1:
            self.idle_since = None
            self.idle_confirmed = False
            if self.waiting:
                if not self.saw_action and self.warrior_policy and self.last_kind:
                    self.warrior_policy.animation_started(self.last_kind, now)
                if not self.saw_action and self.resources and (self.last_key == 'a') and (self.last_kind in (None, 'normal_skill')):
                    self.resources.skill_started()
                self.saw_action = True
            return False
        if self.idle_since is None:
            self.idle_since = now
        if self.waiting:
            if self.saw_action:
                self.waiting = False
                self.idle_confirmed = True
            elif now - self.sent_at < self.start_timeout:
                return False
            else:
                self.waiting = False
                self.stats['start_timeouts'] += 1
                if self.warrior_policy and self.last_kind:
                    self.warrior_policy.no_animation(self.last_kind, now)
                if self.resources and self.last_key == 'a' and (self.last_kind in (None, 'normal_skill')):
                    self.resources.failed_skill(now)
        return now >= self.busy_until and (self.idle_confirmed or now - self.idle_since >= 0.05) and (now - self.last_release >= self.pause)

    def submit(self, keys, attack, now, pickup=False, pickup_context=None, combat_skill=None):
        self.intent = (self.generation, tuple(keys), bool(attack), now)
        self.pickup = pickup
        self.pickup_context = pickup_context
        self.combat_skill = combat_skill

    def dispatch(self, now, animation):
        self.last_pickup_sent = False
        if self.latched or self.intent is None:
            return False
        (generation, keys, attack, created) = self.intent
        self.intent = None
        if generation != self.generation or now - created > 0.15:
            self.stats['stale_intents'] += 1
            self.backend.release()
            return False
        allowed = self.ready(now, animation)
        if attack and (not allowed):
            self.stats['busy_suppressed'] += 1
        key = self.resources.health_decision(now) if self.resources else None
        if key is None and allowed and self.resources:
            key = self.resources.decide(now)
        if not attack and key not in ('minus', 'plus'):
            key = None
        if allowed and key not in ('minus', 'plus') and self.pet_food and self.pet_food.due():
            key = '0'
        utility = bool(allowed and key not in ('minus', 'plus', '0') and self.timed_skill and self.timed_skill.due())
        if utility:
            key = self.timed_skill.key
        special = self.combat_skill if allowed and (not utility) and (key not in ('minus', 'plus', '0')) else None
        if special and special['kind'] == 'aoe' and (key != 'a'):
            special = None
        action = dict(keys=keys, attack=attack and allowed, expires_at=created + 0.15)
        if getattr(self, 'pickup_context', None) is not None:
            action['pickup_context'] = self.pickup_context
        if special:
            action.update(attack=False, tap_key=special['key'], literal_tap=True)
        elif utility:
            action.update(attack=False, tap_key=key, literal_tap=True)
        elif key in ('minus', 'plus', '0'):
            action.update(attack=False, tap_key=key)
        elif key:
            action['attack_key'] = key
        elif self.pickup and (not attack) and (not self.waiting):
            action['keys'] = tuple(keys) + ('z',)
        sent = self.backend.apply(action)
        if special and sent is not False:
            (self.waiting, self.saw_action, self.sent_at) = (True, False, now)
            self.last_key = special['key']
            self.last_kind = 'normal_skill' if special['kind'] == 'aoe' else special['kind']
            self.start_timeout = special.get('start_timeout', 1)
            self.busy_until = now + special.get('min_busy', 0)
            self.last_release = now
            if special['kind'] == 'aoe':
                if self.resources:
                    self.resources.sent('a', now)
                if self.warrior_policy:
                    self.warrior_policy.rush_followup = False
                self.stats['aoe_taps'] = self.stats.get('aoe_taps', 0) + 1
            elif self.warrior_policy:
                self.warrior_policy.sent(special, now)
            self.stats['warrior_skill_taps'] = self.stats.get('warrior_skill_taps', 0) + 1
            return True
        if 'z' in action['keys']:
            self.last_pickup_sent = True
            self.stats['pickup_hold_updates'] = self.stats.get('pickup_hold_updates', 0) + 1
            return False
        if utility and sent is not False:
            self.timed_skill.sent()
            (self.waiting, self.saw_action, self.sent_at) = (True, False, now)
            self.last_key = None
            self.last_kind = None
            self.start_timeout = 1
            self.last_release = now
            self.stats['timed_skill_taps'] = self.stats.get('timed_skill_taps', 0) + 1
            return False
        if key == '0' and sent is not False:
            self.pet_food.sent()
            self.stats['pet_food_taps'] = self.stats.get('pet_food_taps', 0) + 1
            return False
        if key in ('minus', 'plus') and sent is not False:
            if not self.waiting:
                self.last_key = key
            self.resources.sent(key, now)
            return False
        if attack and allowed and (sent is not False):
            if self.warrior_policy:
                self.warrior_policy.rush_followup = False
            self.last_key = key
            self.last_kind = 'normal_skill' if key == 'a' else 'basic'
            self.start_timeout = 1
            if self.resources:
                self.resources.sent(key, now)
            (self.waiting, self.saw_action, self.sent_at) = (True, False, now)
            self.stats['attack_taps'] += 1
            return True
        return False

    def released_attack(self, now):
        self.last_release = now

    def pause_for_verification(self):
        self.latched = True
        self.generation += 1
        self.intent = None
        self.backend.release()
