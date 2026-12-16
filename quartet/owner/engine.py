# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
import math, json, struct, time, random
from . import routes
from .rope_input import grab_keys
from .input_scheduler import read_animation
from .hunt_stability import switch_allowed, route_wait_expired, jump_never_launched
from .hunt_windows import jump_reach, transition_windows, closest_entry
from .spell_targeting import spell_in_range, spell_cast_spacing, SpellChase, casting_position, CastProgress
from .variants import ROPE_VARIANTS, JUMP_VARIANTS
READ_ERRORS = (OSError, RuntimeError, ValueError, OverflowError, struct.error)
MOB_FIELD_SHIFT = 8

class PlatformReturnNeeded(Exception):
    pass

class PlatformReturnComplete(Exception):
    """Interrupt a recovery route as soon as allowed ground is reached."""
    pass

class MotionFailed(RuntimeError):
    pass

class RetargetNeeded(RuntimeError):
    pass

class RoutePending(ValueError):
    pass

def compact_walks(path, patrol=None):
    """Keep transition launch points; combine walks along one connected surface."""
    result = []
    for (point, action) in path:
        same_surface = False
        if result and patrol and (action == result[-1][1] == 'walk'):
            region = patrol.region_at(*point, tolerance=4)
            same_surface = region is not None and region == patrol.region_at(*result[-1][0], tolerance=4)
        if result and action == result[-1][1] == 'walk' and (same_surface or abs(point[1] - result[-1][0][1]) <= 3):
            result[-1] = (point, action)
        else:
            result.append((point, action))
    return result

def same_identity(old, new):
    return old['candidate_mob_id'] == new['candidate_mob_id'] and all((old[k]['controller'] == new[k]['controller'] for k in ('a', 'b')))

def has_death_markers(raw):
    return struct.unpack_from('<I', raw, 1252 + MOB_FIELD_SHIFT)[0] != 0 or struct.unpack_from('<I', raw, 1284 + MOB_FIELD_SHIFT)[0] != 0 or struct.unpack_from('<I', raw, 1292 + MOB_FIELD_SHIFT)[0] == 2147483647

class OwnerEngine:

    def candidate_mob(self, obj):
        mob = self.unrestricted_candidate_mob(obj)
        if self.hunting_area and getattr(self.args, 'attack_shape', 'Melee') == 'Melee' and (self.selection_region(mob) not in self.hunting_area.allowed):
            raise ValueError('Monster outside selected hunting area.')
        return mob

    def unrestricted_candidate_mob(self, obj):
        if self.tracking_executor is None:
            return self.mob(obj)
        if time.monotonic() - self.observations_at > 2 or obj not in self.observed_mobs:
            now = time.monotonic()
            fallback = getattr(self, 'candidate_fallback', None)
            if fallback is None:
                self.candidate_fallback = fallback = {}
            cached = fallback.get(obj)
            if cached and now - cached[0] < 0.25:
                if cached[1] is None:
                    raise ValueError('Candidate live read unavailable.')
                return cached[1]
            try:
                mob = self.mob(obj)
            except READ_ERRORS:
                fallback[obj] = (now, None)
                raise
            if len(fallback) > 10000:
                fallback.clear()
            fallback[obj] = (now, mob)
            return mob
        return self.observed_mobs[obj]

    def movement_context(self, kind, p, landing, rope=None):
        if not getattr(self.args, 'live', False) or getattr(self.args, 'no_movement_learning', False) or 'id' not in self.map or (not self.patrol):
            return None
        if self.movement_learning is None:
            self.movement_learning = MovementLearning(self.map, EXPECTED_PE, [getattr(self.args, 'movement_profile', 'Main'), getattr(self.args, 'hunting_style', 'Auto'), self.args.jump_height, self.args.jump_distance])
        source = self.patrol.region_at(p['x'], p['y'], tolerance=4)
        if source is None:
            return None
        target = dict(atlas=rope.get('_atlas_rope', [rope['x'], rope['y1'], rope['y2']]), live=[rope['x'], rope['y1'], rope['y2']]) if rope else self.patrol.region_at(*landing, tolerance=4)
        if target is None:
            return None
        direction = 1 if landing[0] > p['x'] else -1 if landing[0] < p['x'] else 0
        if rope:
            direction = [direction, 1 if landing[1] > p['y'] else -1]
        key = self.movement_learning.key(kind, source, target, direction, self.measured_run_speed)
        return key

    def record_movement(self, key, variant, success, seconds, stage='transition', details=None):
        if key is None or self.movement_learning is None:
            return
        self.movement_learning.record(key, variant, success, max(0, seconds), stage, details)
        self.report['movement_learning'] = dict(self.movement_learning.summary(), last_result=dict(variant=variant, success=bool(success), stage=stage, seconds=round(max(0, seconds), 3)))

    def jump_learning_plan(self, p, landing):
        key = self.movement_context('jump', p, landing)
        if key is None:
            return None
        source = self.patrol.region_at(p['x'], p['y'], tolerance=4) if self.patrol else None
        target = self.patrol.region_at(*landing, tolerance=4) if self.patrol else None
        identity = (source, target, 1 if landing[0] > p['x'] + 8 else -1 if landing[0] < p['x'] - 8 else 0)
        allowed = {'normal': 1.0}
        if source is not None and target is not None and identity[2]:
            for (name, scale) in JUMP_VARIANTS.items():
                if name != 'normal' and transition_windows(self.patrol, source, target, p['y'], landing[1], 'jump', self.args.jump_height, self.args.jump_distance, scale):
                    allowed[name] = scale
        old = self.pending_jump_learning
        if old and old['variant'] in allowed and (old['identity'][:2] == identity[:2]) and (old['identity'][2] == identity[2] or identity[2] == 0):
            return old
        variant = self.movement_learning.choose(key, allowed)
        self.pending_jump_learning = dict(identity=identity, key=key, variant=variant, began=time.monotonic(), common_walk=0.0)
        return self.pending_jump_learning

    def immediate_melee_range(self, p, m):
        """Ground-level attack opportunity, not a hypothetical jump-attack reach."""
        if getattr(self.args, 'attack_shape', 'Melee') != 'Melee' or not self.patrol:
            return False
        source = self.patrol.region_at(p['x'], p['y'], tolerance=4)
        return source is not None and self.selection_region(m) is not None and (abs(m['a']['x'] - p['x']) <= getattr(self.args, 'reach', 85)) and (abs(m['a']['y'] - p['y']) <= 12)

    def settle(self, destination=None, timeout=3):
        deadline = time.monotonic() + timeout
        stable = 0
        while time.monotonic() < deadline:
            p = self.tick()
            if not p:
                continue
            good = p['foothold_fields_agree'] and int(p['encoded_foothold'], 16) >= 65536
            if destination:
                good = good and abs(p['y'] - destination[1]) <= 12 and (abs(p['x'] - destination[0]) <= 85)
            stable = stable + 1 if good else 0
            if stable >= 3:
                return p
        raise MotionFailed('Grounded landing was not confirmed.')

    def walk(self, point, tolerance=9, timeout=15, through=False):
        deadline = time.monotonic() + timeout
        (best, progressed) = (math.inf, time.monotonic())
        while time.monotonic() < deadline:
            p = self.position()
            dx = point[0] - p['x']
            if self.hunting_style.enabled and self.phase in ('walk', 'warrior_travel'):
                allowed = self.hunting_area.allowed if self.hunting_area and (not self.platform_returning) else None
                try:
                    hop = self.hunting_style.travel_step(time.monotonic(), p, 1 if dx > 0 else -1, self.patrol, abs(dx), allowed)
                except ValueError as exc:
                    raise MotionFailed(str(exc)) from exc
                if hop is not None:
                    self.phase = 'warrior_travel'
                    self.tick(hop['keys'], False)
                    if hop['state'] == 'travel_launch':
                        self.report['warrior_travel_jumps'] = self.report.get('warrior_travel_jumps', 0) + 1
                    if abs(dx) < best - 4:
                        (best, progressed) = (abs(dx), time.monotonic())
                    if time.monotonic() - progressed > 2:
                        raise MotionFailed('Warrior travel jump made no horizontal progress.')
                    continue
                self.phase = 'walk'
            if abs(dx) <= tolerance:
                if through:
                    return p
                self.keys()
                if getattr(self.args, 'attack_shape', 'Melee') == 'Melee' and tolerance <= 3:
                    self.pulse((), 0.08)
                p = self.position()
                if abs(point[0] - p['x']) <= tolerance:
                    return p
                continue
            if abs(dx) < best - 4:
                (best, progressed) = (abs(dx), time.monotonic())
            if time.monotonic() - progressed > 2:
                raise MotionFailed('Walking made no progress.')
            if abs(dx) < 35 and tolerance <= 3 and (not through) and (getattr(self.args, 'attack_shape', 'Melee') == 'Melee'):
                self.pulse(('Right' if dx > 0 else 'Left',), 0.035)
                self.pulse((), 0.12)
            else:
                side = 'Right' if dx > 0 else 'Left'
                now = time.monotonic()
                if getattr(self.args, 'navigation_jumps', True) and self.phase == 'walk' and (abs(dx) > 220) and (now >= self.next_navigation_jump) and p['foothold_fields_agree'] and (int(p.get('encoded_foothold', '0'), 16) >= 65536):
                    self.next_navigation_jump = now + random.uniform(6, 12)
                    from .hunt_motion import walking_jump_clear
                    nearby = any((abs(m['a']['x'] - p['x']) < 180 and abs(m['a']['y'] - p['y']) < 40 for m in self.observed_mobs.values()))
                    if not nearby and walking_jump_clear(list(routes.footholds(self.map['foothold'])), list(self.map.get('ladderRope', {}).values()), list(self.map.get('portal', {}).values()), p, side, self.args.jump_height):
                        self.navigation_jump_until = now + 0.12
                        self.report['navigation_jumps'] = self.report.get('navigation_jumps', 0) + 1
                self.tick((side, 'space') if now < self.navigation_jump_until else (side,))
        raise MotionFailed('Walking deadline expired.')

    def pulse(self, keys, seconds):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            self.tick(keys)
        self.keys()

    def run_to_launch(self, point, landing):
        """Enter a legal directional jump approach without a standing stop."""
        p = self.position()
        sign = 1 if landing[0] > point[0] else -1
        distance = (point[0] - p['x']) * sign
        if abs(landing[0] - point[0]) < 20 or not 10 < distance < 240 or abs(p['y'] - point[1]) > 6:
            return False
        self.phase = 'jump_approach'
        event = dict(action='walk', target=list(point), start=[p['x'], p['y']], success=False, blended_into='jump')
        self.report['moves'].append(event)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            p = self.position()
            if not p['foothold_fields_agree'] or abs(p['y'] - point[1]) > 6:
                self.keys()
                raise MotionFailed('Lost ground before jump launch window.')
            if (point[0] - p['x']) * sign <= 10:
                event.update(success=True, end=[p['x'], p['y']])
                return True
            self.tick(('Right' if sign > 0 else 'Left',))
        self.keys()
        raise MotionFailed('Jump launch approach timed out.')

    def approach_transition(self, launch, landing, action):
        """Trigger at the first usable live zone, never at an exact anchor."""
        p = self.position()
        source = self.patrol.region_at(*launch, tolerance=4)
        target = self.patrol.region_at(*landing, tolerance=4)
        learned = self.jump_learning_plan(p, landing) if action == 'jump' else None
        reach_scale = JUMP_VARIANTS[learned['variant']] if learned else 1.0
        windows = transition_windows(self.patrol, source, target, launch[1], landing[1], action, getattr(self.args, 'jump_height', 78), getattr(self.args, 'jump_distance', 120), reach_scale)
        if action == 'step_down':
            adapted = self.live_drop(launch, landing)
            if adapted is not None:
                return (adapted, 'drop')
            if not windows or any((lo <= p['x'] <= hi for (lo, hi) in windows)):
                return None
        if not windows:
            if action == 'drop' and source is not None and (target is not None):
                self.walk(launch, tolerance=3)
                adapted = self.live_drop(launch, landing)
                if adapted is not None:
                    return (adapted, 'drop')
            if action == 'jump' and source is not None and (target is not None):
                self.walk(launch, tolerance=3)
                p = self.position()
                rise = p['y'] - landing[1]
                reach = jump_reach(getattr(self.args, 'jump_height', 78), rise, getattr(self.args, 'jump_distance', 120))
                if p['foothold_fields_agree'] and int(p.get('encoded_foothold', '0'), 16) >= 65536 and (self.patrol.region_at(p['x'], p['y'], tolerance=4) == source) and (abs(p['y'] - launch[1]) <= 6) and (12 <= rise <= getattr(self.args, 'jump_height', 78)) and (abs(p['x'] - landing[0]) <= reach):
                    self.report['slope_launches'] = self.report.get('slope_launches', 0) + 1
                    return (landing, 'jump')
            raise MotionFailed('No legal transition zone between the planned platforms.')
        event = dict(action='walk', target=list(launch), start=[p['x'], p['y']], success=False, live_zone=True, windows=windows)
        self.report.setdefault('moves', []).append(event)
        self.phase = 'transition_approach'
        deadline = time.monotonic() + max(4, min(20, abs(closest_entry(p['x'], windows) - p['x']) / 100 + 3))
        while time.monotonic() < deadline:
            p = self.position()
            if self.patrol.region_at(p['x'], p['y'], tolerance=4) != source:
                self.keys()
                raise MotionFailed('Platform changed during transition approach; replan.')
            if learned and abs(landing[0] - p['x']) > getattr(self.args, 'jump_distance', 120) + 40:
                learned['common_walk'] = time.monotonic() - learned['began']
            adapted = self.live_launch(launch, landing) if action == 'jump' else self.live_drop(launch, landing)
            if adapted is not None:
                if action == 'jump' and getattr(self, 'flowing_navigation_jumps', False):
                    self.arm_flowing_jump(adapted)
                event.update(success=True, end=[p['x'], p['y']], trigger_x=p['x'])
                self.report['zone_transitions'] = self.report.get('zone_transitions', 0) + 1
                return (adapted, 'jump' if action == 'jump' else 'drop')
            if action == 'step_down' and any((lo <= p['x'] <= hi for (lo, hi) in windows)):
                return None
            entry = closest_entry(p['x'], windows)
            if abs(entry - p['x']) < 1:
                (lo, hi) = min(windows, key=lambda w: abs((w[0] + w[1]) / 2 - p['x']))
                entry = (lo + hi) / 2
            side = 'Right' if entry > p['x'] else 'Left'
            if action == 'jump' and getattr(self, 'flowing_navigation_jumps', False):
                self.keys((side,))
                time.sleep(0.025)
            else:
                self.tick((side,))
        self.keys()
        raise MotionFailed('Transition zone approach timed out.')

    def flow_walkoff(self, point):
        p = self.position()
        side = 'Right' if point[0] > p['x'] else 'Left'
        wanted = self.patrol.region_at(*point, tolerance=4) if self.patrol else None
        deadline = time.monotonic() + max(4, min(20, abs(point[0] - p['x']) / 100 + 3))
        while time.monotonic() < deadline:
            p = self.tick((side,))
            if p is None:
                continue
            landed = self.patrol.region_at(p['x'], p['y'], tolerance=4) == wanted if wanted is not None else abs(p['y'] - point[1]) <= 3
            if p['foothold_fields_agree'] and int(p['encoded_foothold'], 16) >= 65536 and landed:
                self.keys()
                self.settle((p['x'], p['y']))
                return
            if p['y'] > point[1] + 25:
                break
        self.keys()
        raise MotionFailed('Walk-off did not land on the intended platform.')

    def grab_rope(self, point, direction):
        """Acquire a rope using fresh positions and verify a vertical lock."""
        p = self.position()
        from .hunt_motion import rope_for_move
        rope = rope_for_move(self.map['ladderRope'].values(), point, p, direction, routes.footholds(self.map['foothold']), self.args.jump_height)
        if rope is None:
            raise MotionFailed('Planned rope is missing from map geometry.')
        learn_key = self.movement_context('rope', p, point, rope)
        valid_variants = dict(ROPE_VARIANTS)
        if learn_key is not None and direction == 'Up':
            from .hunt_motion import height
            source = self.patrol.region_at(p['x'], p['y'], tolerance=4)
            valid_variants = {}
            if source is not None:
                side = 1 if rope['x'] > p['x'] else -1
                for (name, distance) in ROPE_VARIANTS.items():
                    launch_x = rope['x'] if name == 'aligned' else p['x'] if abs(rope['x'] - p['x']) <= distance else rope['x'] - side * distance
                    ys = [y for f in self.patrol.regions[source]['floors'] if (y := height(f, launch_x)) is not None]
                    if ys and min(ys) - rope['y2'] <= self.args.jump_height + 3:
                        valid_variants[name] = distance
            if not valid_variants:
                learn_key = None
        variant = self.movement_learning.choose_rope(learn_key, valid_variants) if learn_key is not None and direction == 'Up' else 'run_45'
        launch_distance = 45 if variant == 'aligned' else ROPE_VARIANTS[variant]
        attempt_began = time.monotonic()
        common_walk = 0.0
        origin_y = p['y']
        origin_region = self.patrol.region_at(p['x'], p['y'], tolerance=4) if self.patrol else None
        if direction == 'Up' and abs(point[0] - p['x']) <= 45 and (origin_y - rope['y2'] > self.args.jump_height + 3):
            raise MotionFailed('Rope is out of jump reach from the current platform; replan.')
        side_launch = None
        if direction == 'Up' and origin_region is not None:
            region = self.patrol.regions[origin_region]
            from .hunt_motion import height
            if not any((height(f, rope['x']) is not None for f in region['floors'])):
                from .rope_routes import side_rope_entries
                candidates = side_rope_entries(rope, region['floors'], self.args.jump_height, self.args.jump_distance)
                if not candidates:
                    raise MotionFailed('No reachable side launch for rope from current platform.')
                side_launch = min((c['source'] for c in candidates), key=lambda q: abs(q[0] - p['x']))
                p = self.position()
                launch_distance = abs(rope['x'] - p['x']) + 1
                learn_key = self.movement_context('side_rope_v2', p, point, rope)
                side_options = {}
                for margin in (24, 36, 48, 12):
                    options = side_rope_entries(rope, region['floors'], self.args.jump_height, self.args.jump_distance, margin=margin)
                    if options:
                        side_options['edge_' + str(margin)] = min((c['source'] for c in options), key=lambda q: abs(q[0] - p['x']))
                if not side_options:
                    raise MotionFailed('No side launch with safe takeoff margin; replan.')
                variant = self.movement_learning.choose(learn_key, side_options) if learn_key is not None else next(iter(side_options))
                side_launch = side_options[variant]
        if getattr(self, 'prefer_aligned_ropes', False) and side_launch is None and (direction == 'Up'):
            variant = 'aligned'
        dx = point[0] - p['x']
        self.phase = 'rope_approach'
        deadline = time.monotonic() + max(4, min(15, abs(dx) / 100 + 2))
        while time.monotonic() < deadline:
            p = self.position()
            dx = point[0] - p['x']
            if abs(dx) > 60:
                common_walk = time.monotonic() - attempt_began
            if abs(dx) <= launch_distance:
                break
            side = 'Right' if dx > 0 else 'Left'
            self.tick((side, direction) if direction != 'Up' and abs(dx) <= 80 else (side,))
        if abs(dx) > launch_distance:
            raise MotionFailed('Rope approach timed out.')

        def acquire(moving):
            self._rope_transition_active = True
            current = self.position()
            launch_side = 'Right' if rope['x'] > current['x'] else 'Left'
            launch_y = current['y']
            if direction == 'Up' and (not current.get('foothold_fields_agree') or int(current.get('encoded_foothold', '0'), 16) < 65536):
                self.keys()
                return False
            if direction == 'Up' and launch_y - rope['y2'] > self.args.jump_height + 3:
                return False
            self.last_rope_launch = dict(x=current['x'], y=launch_y, rope_bottom=rope['y2'])
            print('HUNT_ROPE_LAUNCH ' + json.dumps(dict(x=current['x'], y=launch_y, rope_x=rope['x'], rope_bottom=rope['y2'], moving=moving)), flush=True)
            catch = (rope['x'], max(rope['y1'] + 4, min(current['y'], rope['y2'] - 8)))
            area = getattr(self, 'hunting_area', None)
            self._rope_jump_validated = False
            if direction == 'Up':
                if area and (not area.jump_allowed((current['x'], current['y']), catch, self.args.jump_height)):
                    raise MotionFailed('Rope catch trajectory leaves the selected hunting boundary.')
                self._rope_jump_validated = True
            began = time.monotonic()
            took_off = False
            (locked, last_y) = (0, None)
            column_samples = 0
            previous = None
            jump_began = None
            while time.monotonic() - began < 1.4:
                keys = [direction]
                now = time.monotonic()
                delta = rope['x'] - current['x']
                closing = 0
                if previous and 0.01 <= now - previous[0] <= 0.3:
                    speed = (current['x'] - previous[1]) / (now - previous[0])
                    closing = max(0, min(250, speed * (1 if delta > 0 else -1)))
                if (moving or abs(delta) > 8) and abs(delta) > 3:
                    keys.append('Right' if delta > 0 else 'Left')
                previous = (now, current['x'])
                if direction == 'Up':
                    can_jump = True
                    if jump_began is None and getattr(self, 'actor', None) and getattr(self, 'reader', None):
                        try:
                            animation = read_animation(self.reader, self.actor)
                            can_jump = animation is not None and animation.action == -1
                        except READ_ERRORS:
                            can_jump = False
                    if jump_began is None and can_jump:
                        jump_began = now
                    keys = grab_keys(now - jump_began, moving, launch_side) if jump_began is not None else ()
                    if jump_began is not None and (not took_off) and (now - jump_began > 0.4):
                        self.keys()
                        print('HUNT_ROPE_NO_TAKEOFF ' + json.dumps(dict(x=current['x'], y=current['y'])), flush=True)
                        return False
                old = current
                sample = self.tick(tuple(keys))
                if sample is None:
                    continue
                current = self.position()
                on_column = abs(current['x'] - rope['x']) <= 0.75
                in_span = rope['y1'] - 3 <= current['y'] <= rope['y2'] + 3
                airborne = int(current.get('encoded_foothold', '0x0'), 16) < 65536
                took_off = took_off or airborne or current['y'] < launch_y - 8
                shifted = not on_column and airborne and in_span and (abs(current['x'] - rope['x']) <= 120) and (abs(current['x'] - old['x']) <= 0.75) and ((current['y'] - old['y']) * (-1 if direction == 'Up' else 1) > 0.5) and (time.monotonic() - began >= 0.2) and any((key in keys for key in ('Left', 'Right')))
                column_samples = column_samples + 1 if shifted else 0
                if column_samples >= 3:
                    previous_x = rope['x']
                    from .rope_navigation import remember_column
                    remember_column(self.map, rope, current['x'])
                    self.route_cache.clear()
                    self.route_requests.clear()
                    self.route_failures.clear()
                    if self.route_future is not None:
                        self.route_future[1].cancel()
                        self.route_future = None
                    self.report.setdefault('rope_column_updates', []).append(dict(old_x=previous_x, x=current['x'], y=current['y']))
                    print('HUNT_ROPE_COLUMN_UPDATED ' + json.dumps(self.report['rope_column_updates'][-1]), flush=True)
                    self.keys((direction,))
                    return True
                if on_column and in_span and airborne:
                    progressing = abs(current['x'] - old['x']) <= 0.75 and (last_y is None or (current['y'] - last_y) * (-1 if direction == 'Up' else 1) > 0.5)
                    locked = locked + 1 if progressing else 0
                    last_y = current['y']
                    if locked >= (4 if rope.get('span_unverified') else 2) and (not rope.get('span_unverified') or time.monotonic() - began >= 0.65):
                        self.keys((direction,))
                        return True
                else:
                    (locked, last_y) = (0, None)
                if current['y'] > launch_y + 25:
                    break
            self.keys()
            return False

        def learned_attempt(name, moving, began, walking=0):
            details = dict(rope_x=rope['x'], speed=round(self.measured_run_speed, 1))
            self.last_rope_launch = None
            if side_launch is not None:
                region = self.patrol.regions[origin_region]
                from .hunt_motion import height
                sign = 1 if rope['x'] > side_launch[0] else -1
                run_x = side_launch[0] - sign * 40
                ys = [y for f in region['floors'] if (y := height(f, run_x)) is not None]
                if not ys:
                    raise MotionFailed('No grounded run-up for side rope entry.')
                self.walk((run_x, min(ys, key=lambda y: abs(y - side_launch[1]))), tolerance=3)
                ready_deadline = time.monotonic() + 1.5
                while getattr(self, 'reader', None) and getattr(self, 'actor', None):
                    animation = read_animation(self.reader, self.actor)
                    if animation is not None and animation.action == -1:
                        break
                    if time.monotonic() >= ready_deadline:
                        raise MotionFailed('Attack animation prevented safe rope run-up.')
                    self.tick(())
                self.walk(side_launch, tolerance=3, through=True)
                moving = True
            self.keys(('Right' if rope['x'] > self.position()['x'] else 'Left',) if moving else ())
            try:
                locked = acquire(moving)
            except MotionFailed:
                self.record_movement(learn_key, name, False, time.monotonic() - began - walking, 'acquire', details)
                raise
            finally:
                self._rope_jump_validated = False
            if self.last_rope_launch:
                details.update(self.last_rope_launch)
            self.record_movement(learn_key, name, locked, time.monotonic() - began - walking, 'acquire', details)
            if locked and learn_key is not None:
                self.movement_attempt = dict(key=learn_key, variant=name, began=began, walking=walking, details=details)
            return locked
        if variant == 'aligned' and side_launch is None:
            self.walk((rope['x'], self.position()['y']), tolerance=3)
            if getattr(self, 'prefer_aligned_ropes', False):
                self.pulse((), 0.18)
                self.walk((rope['x'], self.position()['y']), tolerance=3)
                self.await_movement_idle()
        if learned_attempt(variant, variant != 'aligned', attempt_began, common_walk):
            self.report['smooth_rope_grabs'] = self.report.get('smooth_rope_grabs', 0) + 1
            return rope
        self.keys()
        grounded = self.settle(timeout=2)
        same_surface = origin_region is not None and self.patrol and (self.patrol.region_at(grounded['x'], grounded['y'], tolerance=4) == origin_region)
        if not same_surface and abs(grounded['y'] - origin_y) > 12:
            raise MotionFailed('Missed rope and landed on a different platform; replan from live position.')
        print('HUNT_ROPE_RETRY ' + json.dumps(dict(x=grounded['x'], y=grounded['y'], same_surface=bool(same_surface), rope_x=rope['x'])), flush=True)
        retry_began = time.monotonic()
        if side_launch is not None:
            alternatives = {k: v for (k, v) in side_options.items() if k != variant}
            if alternatives:
                variant = self.movement_learning.choose(learn_key, alternatives) if learn_key is not None else next(iter(alternatives))
                side_launch = alternatives[variant]
        self.walk(side_launch if side_launch is not None else (point[0], grounded['y']), tolerance=3)
        self.report['rope_alignment_retries'] = self.report.get('rope_alignment_retries', 0) + 1
        if not learned_attempt(variant if side_launch is not None else 'aligned', False, retry_began):
            raise MotionFailed('Rope lock was not confirmed; replan from live position.')
        return rope

    def use_portal(self, point):
        p = self.position()
        choices = [(source, dest) for (source, dest) in routes.local_portals(self.map) if math.dist((dest['x'], dest['y']), point) <= 3 and abs(p['y'] - source['y']) <= 40]
        if not choices:
            raise MotionFailed('No verified local portal entrance for this route.')
        (source, dest) = min(choices, key=lambda pair: math.dist((p['x'], p['y']), (pair[0]['x'], pair[0]['y'])))
        if abs(p['x'] - source['x']) > 40:
            raise MotionFailed('Portal entrance was not reached; replan from live position.')
        self.walk((source['x'], source['y']), tolerance=3)
        self.phase = 'portal'
        self.keys(())
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            self.pulse(('Up',), 0.08)
            self.keys(())
            p = self.position()
            if abs(p['x'] - dest['x']) <= 35 and abs(p['y'] - dest['y']) <= 60:
                self.settle((dest['x'], dest['y']))
                return
            if abs(p['x'] - source['x']) > 40 or abs(p['y'] - source['y']) > 60:
                raise MotionFailed('Portal arrived at an unexpected position; replan.')
        raise MotionFailed('Portal activation was not confirmed; replan.')

    def shift_for_drop(self, column, before):
        """Hold one direction to cross a safe column; never tap-align/reverse."""
        from .hunt_motion import drop_column
        floors = list(routes.footholds(self.map['foothold']))
        ropes = list(self.map.get('ladderRope', {}).values())
        sign = 1 if column[0] > before['x'] else -1
        side = 'Right' if sign > 0 else 'Left'
        projected = dict(before, x=column[0] + sign * 18)
        safe = drop_column(floors, ropes, projected, (projected['x'], column[1]))
        if safe is None or abs(safe[0] - projected['x']) > 1:
            raise MotionFailed('Rope-clearance move has insufficient braking room.')
        deadline = time.monotonic() + 3
        self.phase = 'drop_clearance'
        try:
            while time.monotonic() < deadline:
                p = self.position()
                if not p['foothold_fields_agree'] or int(p.get('encoded_foothold', '0'), 16) < 65536 or abs(p['y'] - before['y']) > 4:
                    raise MotionFailed('Source platform changed during rope clearance.')
                if (p['x'] - column[0]) * sign >= -2:
                    live = drop_column(floors, ropes, p, (p['x'], column[1]))
                    if live is None or abs(live[0] - p['x']) > 1:
                        raise MotionFailed('No verified drop at the live clearance position.')
                    return (live, p)
                self.tick((side,))
            raise MotionFailed('Rope-clearance move timed out.')
        finally:
            self.keys()

    def drop_to(self, point, before):
        geometry = getattr(self, 'map', None)
        floors = list(routes.footholds(geometry['foothold'])) if geometry else []
        ropes = list(geometry.get('ladderRope', {}).values()) if geometry else []
        from .hunt_motion import drop_column, rope_exit
        if ropes and any((abs(before['x'] - r['x']) < 18 and r['y1'] - 12 <= before['y'] <= r['y2'] + 12 for r in ropes)):
            column = drop_column(floors, ropes, before, point)
            if column is None:
                raise MotionFailed('No rope-free down-jump column on the source platform.')
            if abs(column[0] - before['x']) > 3:
                (point, before) = self.shift_for_drop(column, before)
                self.report['rope_avoiding_drops'] = self.report.get('rope_avoiding_drops', 0) + 1
        self.phase = 'drop'
        for attempt in range(2):
            if attempt:
                self.pulse((), 0.04)
                self.report['drop_retries'] = self.report.get('drop_retries', 0) + 1
            self.pulse(('Down',), 0.12 if attempt else 0.06)
            self.pulse(('Down', 'space'), 0.18 if attempt else 0.15)
            deadline = time.monotonic() + 0.5
            while time.monotonic() < deadline:
                p = self.tick()
                if p and (not p['foothold_fields_agree'] or int(p.get('encoded_foothold', '0'), 16) < 65536 or p['y'] > before['y'] + 8):
                    rope = next((r for r in ropes if abs(p['x'] - r['x']) < 2 and r['y1'] - 3 <= p['y'] <= r['y2'] + 3), None)
                    if rope and p['y'] - before['y'] < 45:
                        check_until = time.monotonic() + 0.18
                        initial_y = p['y']
                        while time.monotonic() < check_until:
                            sample = self.tick()
                            if sample:
                                p = sample
                        if abs(p['y'] - initial_y) < 3 and int(p.get('encoded_foothold', '0'), 16) < 65536:
                            exit_point = rope_exit(floors, p, point)
                            if exit_point is None:
                                raise MotionFailed('Down-jump acquired a rope; no verified jump-off landing.')
                            self.pulse(('Right' if exit_point[0] > p['x'] else 'Left', 'space'), 0.12)
                            self.report['rope_grab_recoveries'] = self.report.get('rope_grab_recoveries', 0) + 1
                            return self.settle(exit_point, 4)
                    return self.settle(point, 4)
        raise MotionFailed('Drop did not leave the source platform.')

    def dismount_rope_top(self, rope, landing, next_point=None):
        """Leave a rope column onto a verified nearby floor before resuming combat."""
        from .hunt_motion import height
        p = self.position()
        if abs(p['x'] - rope['x']) > 4 or abs(p['y'] - rope['y1']) > 16:
            return None
        floors = list(routes.footholds(self.map['foothold']))
        choices = []
        wanted = self.patrol.region_at(*landing, tolerance=12) if self.patrol else None
        for dx in (-32, 32):
            x = rope['x'] + dx
            for floor in floors:
                y = height(floor, x)
                if y is None or not -getattr(self.args, 'jump_height', 78) + 8 <= y - p['y'] <= 40:
                    continue
                region = self.patrol.region_at(x, y, tolerance=4) if self.patrol else None
                if wanted is not None and region != wanted:
                    continue
                if self.hunting_area and (not self.platform_returning) and (region not in self.hunting_area.allowed or (getattr(self.hunting_area, 'boundary', None) and (not self.hunting_area.contains(x, y)))):
                    continue
                choices.append((abs(x - (next_point[0] if next_point else p['x'])), abs(y - p['y']), x, y))
        if not choices:
            return None
        (_, _, x, y) = min(choices)
        side = 'Right' if x > p['x'] else 'Left'
        self.phase = 'rope_dismount'
        self.combat.facing = None
        self.keys(())
        deadline = time.monotonic() + 2.5
        stable = stalled = 0
        previous = p
        alternate_region = None
        alternate_samples = 0
        jump_until = time.monotonic() + 0.12 if int(p.get('encoded_foothold', '0'), 16) < 65536 else 0
        jumped = bool(jump_until)
        while time.monotonic() < deadline:
            names = [side] if abs(p['x'] - rope['x']) < 28 else []
            if time.monotonic() < jump_until:
                names.append('space')
            sample = self.tick(tuple(names))
            if sample is None:
                continue
            p = sample
            grounded = p['foothold_fields_agree'] and int(p.get('encoded_foothold', '0'), 16) >= 65536
            region = self.patrol.region_at(p['x'], p['y'], tolerance=4) if self.patrol else None
            good = grounded and abs(p['x'] - rope['x']) >= 18 and (wanted is None or region == wanted)
            alternate = next_point is not None and grounded and (region is not None) and (wanted is not None) and (region != wanted) and (abs(p['x'] - rope['x']) >= 18) and (-getattr(self.args, 'jump_height', 78) - 12 <= p['y'] - rope['y1'] <= 40) and (not self.hunting_area or self.platform_returning or region in self.hunting_area.allowed)
            alternate_samples = alternate_samples + 1 if alternate and region == alternate_region else 1 if alternate else 0
            alternate_region = region if alternate else None
            if alternate_samples >= 2:
                self.keys(())
                self.report['rope_top_alternate_landings'] = self.report.get('rope_top_alternate_landings', 0) + 1
                raise RetargetNeeded('Rope exit landed on another safe platform; replan from live position.')
            stable = stable + 1 if good else 0
            if stable >= 2:
                self.report['rope_top_dismounts'] = self.report.get('rope_top_dismounts', 0) + 1
                self.report['rope_top_jump_offs'] = self.report.get('rope_top_jump_offs', 0) + int(jumped)
                if next_point is not None and self.patrol and (self.patrol.region_at(*next_point, tolerance=4) == region) and (abs(next_point[0] - p['x']) > 9):
                    self.keys(('Right' if next_point[0] > p['x'] else 'Left',))
                    return True
                self.keys(())
                return False
            stalled = stalled + 1 if abs(p['x'] - previous['x']) < 0.75 and (not grounded) else 0
            if stalled >= 3 and (not jumped):
                jump_until = time.monotonic() + 0.12
                jumped = True
            previous = p
        self.keys(())
        raise MotionFailed('Rope-top dismount did not confirm a safe landing.')

    def finish_climb(self, landing, direction, next_point=None):
        self.phase = 'rope_dismount'
        if direction == 'Up' and getattr(self, 'map', {}).get('ladderRope'):
            p = self.position()
            rope = next((r for r in self.map.get('ladderRope', {}).values() if abs(r['x'] - p['x']) <= 4 and abs(r['y1'] - landing[1]) <= 16), None)
            if rope:
                result = self.dismount_rope_top(rope, landing, next_point)
                if result is not None:
                    return result
        deadline = time.monotonic() + 1
        stable = 0
        while time.monotonic() < deadline:
            p = self.tick((direction,) if not stable else ())
            good = p and p['foothold_fields_agree'] and (int(p.get('encoded_foothold', '0'), 16) >= 65536) and (abs(p['y'] - landing[1]) <= 12)
            stable = stable + 1 if good else 0
            if stable < 2:
                continue
            if next_point is not None and self.patrol and (abs(next_point[0] - p['x']) > 9) and (abs(next_point[1] - p['y']) <= 12):
                region = self.patrol.region_at(p['x'], p['y'], tolerance=4)
                if region is not None and region == self.patrol.region_at(*next_point, tolerance=4):
                    self.keys(('Right' if next_point[0] > p['x'] else 'Left',))
                    self.report['climb_walk_handoffs'] = self.report.get('climb_walk_handoffs', 0) + 1
                    return True
            self.keys()
            return False
        self.pulse((direction,), 0.25)
        self.settle(landing)
        return False

    def climb_and_jump_sideways(self, point, action, acquired_rope=None):
        (_, x, top, bottom, exit_y) = action.split(':')
        (x, top, bottom, exit_y) = map(float, (x, top, bottom, exit_y))
        rope = next((r for r in self.map.get('ladderRope', {}).values() if abs(r['x'] - x) < 1 and abs(r['y1'] - top) < 1 and (abs(r['y2'] - bottom) < 1)), None)
        if rope is None or not top <= exit_y <= bottom:
            raise MotionFailed('Side-exit rope geometry changed.')
        acquired = acquired_rope if acquired_rope is not None else self.grab_rope((x, exit_y), 'Up')
        if isinstance(acquired, dict):
            x = acquired['x']
        self.phase = 'jump_climb'
        current = self.position()
        direction = 'Up' if current['y'] > exit_y else 'Down'
        if self.hunting_area and getattr(self.hunting_area, 'boundary', None) and (not self.platform_returning):
            from .area_geometry import segment_inside
            if not segment_inside(self.hunting_area.boundary, (current['x'], current['y']), (x, exit_y)):
                raise MotionFailed('Rope climb would leave the drawn hunting area.')
        deadline = time.monotonic() + max(4, min(20, abs(current['y'] - exit_y) / 90 + 3))
        while time.monotonic() < deadline:
            p = self.tick((direction,))
            if p and abs(p['x'] - x) <= 3 and (p['y'] <= exit_y + 3 if direction == 'Up' else p['y'] >= exit_y - 3):
                break
        else:
            raise MotionFailed('Rope side-exit height was not reached.')
        side = 'Right' if point[0] > x else 'Left'
        self.phase = 'rope_side_jump'
        self.keys(())
        if acquired_rope is not None:
            before = self.position()
            if self.hunting_area and getattr(self.hunting_area, 'boundary', None) and (not self.platform_returning):
                if not self.hunting_area.jump_allowed((before['x'], before['y']), point, min(24, getattr(self.args, 'jump_height', 78))):
                    raise MotionFailed('Rope exit jump would leave the drawn hunting area.')
            self.jump_to_landing(point, before)
            self.report['rope_side_jumps'] = self.report.get('rope_side_jumps', 0) + 1
            return
        began = time.monotonic()
        while time.monotonic() - began < 0.12:
            self.tick((side, 'space'))
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            p = self.tick((side,))
            if p and (p['x'] - point[0]) * (1 if side == 'Right' else -1) >= 0:
                self.keys(())
                self.settle(point, timeout=3)
                self.report['rope_side_jumps'] = self.report.get('rope_side_jumps', 0) + 1
                return
        raise MotionFailed('Rope side jump did not reach the landing platform.')

    def transfer_ropes(self, point, action, source_acquired=None):
        spec = json.loads(action.split(':', 1)[1])

        def resolve(values):
            rope = next((r for r in self.map.get('ladderRope', {}).values() if all((abs(r[k] - v) < 1 for (k, v) in zip(('x', 'y1', 'y2'), values)))), None)
            if rope is None:
                raise MotionFailed('Rope transfer geometry changed; replan.')
            return rope
        (source, target) = (resolve(spec['source']), resolve(spec['target']))
        launch_y = spec['launch_y']
        catch_y = spec['catch_y']
        if not source['y1'] <= launch_y <= source['y2'] or not target['y1'] <= catch_y <= target['y2']:
            raise MotionFailed('Rope transfer height is outside the rope span.')
        acquired = source_acquired if source_acquired is not None else self.grab_rope((source['x'], launch_y), 'Up')
        if isinstance(acquired, dict):
            source = acquired
        from .rope_routes import transfer_heights
        p = self.position()
        heights = transfer_heights(source, target, self.args.jump_height, self.args.jump_distance, current_y=p['y'])
        if heights is None:
            raise MotionFailed('Live rope geometry is outside transfer reach; replan.')
        (launch_y, catch_y) = heights
        if self.hunting_area and getattr(self.hunting_area, 'boundary', None) and (not self.platform_returning):
            from .area_geometry import segment_inside
            if not segment_inside(self.hunting_area.boundary, (p['x'], p['y']), (source['x'], launch_y)):
                raise MotionFailed('Transfer climb would leave the drawn hunting area.')
        self._rope_transition_active = True
        self.phase = 'rope_transfer_climb'
        direction = 'Up' if p['y'] > launch_y else 'Down'
        deadline = time.monotonic() + max(4, min(20, abs(p['y'] - launch_y) / 90 + 3))
        sign = -1 if direction == 'Up' else 1
        while (p['y'] - launch_y) * sign < -3 and time.monotonic() < deadline:
            sample = self.tick((direction,))
            if sample:
                p = sample
        if abs(p['y'] - launch_y) > 16:
            raise MotionFailed('Rope transfer launch height was not reached.')
        catch_y += p['y'] - launch_y
        if not target['y1'] + 4 <= catch_y <= target['y2'] - 4:
            raise MotionFailed('Live launch would miss the second rope span.')
        if self.hunting_area and getattr(self.hunting_area, 'boundary', None) and (not self.platform_returning):
            if not self.hunting_area.jump_allowed((source['x'], p['y']), (target['x'], catch_y), min(24, self.args.jump_height)):
                raise MotionFailed('Rope transfer would leave the drawn hunting area.')
        self.report.setdefault('rope_transfers', []).append(dict(source_x=source['x'], target_x=target['x'], launch_y=p['y'], planned_launch_y=launch_y, planned_catch_y=catch_y, success=False))
        event = self.report['rope_transfers'][-1]
        del self.report['rope_transfers'][:-100]
        self.keys(())
        began = time.monotonic()
        locked = 0
        previous = None
        up_latched = False
        self.phase = 'rope_transfer_jump'
        event['trace'] = []
        event['up_held_updates'] = 0
        while time.monotonic() - began < 1.8:
            age = time.monotonic() - began
            delta = target['x'] - p['x']
            keys = []
            if abs(delta) > 3:
                keys.append('Right' if delta > 0 else 'Left')
            if age < 0.12:
                keys.append('space')
            if age >= 0.08 and abs(p['x'] - source['x']) >= 8:
                up_latched = True
            if up_latched:
                keys.append('Up')
            sample = self.tick(tuple(keys))
            if not sample:
                continue
            p = sample
            event['up_held_updates'] += int('Up' in keys)
            if len(event['trace']) < 40:
                event['trace'].append(dict(t=round(time.monotonic() - began, 3), x=p['x'], y=p['y'], keys=list(keys)))
            in_span = target['y1'] - 1 <= p['y'] <= target['y2'] - 2
            airborne = int(p.get('encoded_foothold', '0'), 16) < 65536
            at_top = abs(p['y'] - target['y1']) <= 3
            progress = previous is not None and abs(p['x'] - previous['x']) <= 0.75 and ('Up' in keys) and (p['y'] < previous['y'] - 0.5 or (at_top and abs(p['y'] - previous['y']) <= 0.75))
            locked = locked + 1 if abs(p['x'] - target['x']) <= 1.5 and in_span and airborne and progress else 0
            previous = p
            if locked >= 3:
                self.keys(('Up',))
                event.update(success=True, caught_y=p['y'])
                final = f"rope_jump:{target['x']}:{target['y1']}:{target['y2']}:{spec['exit_y']}"
                self.climb_and_jump_sideways(point, final, acquired_rope=target)
                return
            if age > 0.2 and p.get('foothold_fields_agree') and (int(p.get('encoded_foothold', '0'), 16) >= 65536):
                event.update(failure='landed before second rope lock', last_x=p['x'], last_y=p['y'])
                raise MotionFailed('Rope transfer landed before confirming the second rope; replan.')
        self.keys(())
        event.update(failure='second rope grab timed out', last_x=p['x'], last_y=p['y'])
        raise MotionFailed('Second rope grab was not confirmed; replan from live position.')

    def jump_to(self, point, before, next_point=None):
        if self.hunting_area and getattr(self.hunting_area, 'boundary', None) and (not self.platform_returning):
            if not self.hunting_area.jump_allowed((before['x'], before['y']), point, getattr(self.args, 'jump_height', 78)):
                raise MotionFailed('Jump would leave the drawn hunting area.')
        trial = self.jump_learning_plan(before, point)
        began = trial['began'] if trial else time.monotonic()
        walking = trial.get('common_walk', 0) if trial else 0
        self._jump_transition_active = True
        try:
            result = self.jump_to_landing(point, before, next_point)
        except MotionFailed:
            if trial:
                self.record_movement(trial['key'], trial['variant'], False, time.monotonic() - began - walking, details=dict(start=[before['x'], before['y']], target=list(point)))
            raise
        else:
            if trial:
                self.record_movement(trial['key'], trial['variant'], True, time.monotonic() - began - walking, details=dict(start=[before['x'], before['y']], target=list(point)))
            return result
        finally:
            self.pending_jump_learning = None
            self._jump_transition_active = False

    def jump_to_landing(self, point, before, next_point=None):
        """Confirm the destination floor, flowing across a small intervening ledge."""
        side = ('Right' if point[0] > before['x'] else 'Left') if abs(point[0] - before['x']) > 8 else None
        sign = 1 if side == 'Right' else -1
        wanted = self.patrol.region_at(*point, tolerance=4) if self.patrol else None
        from .hunt_motion import jump_landing_band, jump_steering
        source = self.patrol.region_at(before['x'], before['y'], tolerance=4) if self.patrol else None
        band = jump_landing_band(self.patrol.regions[wanted], point) if wanted is not None and wanted != source else None
        if self.hunting_area and getattr(self.hunting_area, 'boundary', None) and (wanted is not None):
            limited = self.hunting_area.walking_region(dict(x=point[0], y=point[1]))
            if limited is not None:
                band = jump_landing_band(limited, point)
        began = time.monotonic()
        airborne = False
        stable = 0
        current = before
        velocity = 0
        sample_at = began
        ledge_flow = False
        while time.monotonic() - began < 2.2:
            steer = jump_steering(current['x'], velocity, band) if band and (not ledge_flow) else side
            keys = [steer] if steer else []
            if time.monotonic() - began < 0.15:
                keys.append('space')
            p = self.tick(tuple(keys))
            if p is None:
                continue
            now = time.monotonic()
            dt = now - sample_at
            if 0.01 <= dt <= 0.3:
                velocity = max(-400, min(400, (p['x'] - current['x']) / dt))
            current = p
            sample_at = now
            grounded = p['foothold_fields_agree'] and int(p.get('encoded_foothold', '0'), 16) >= 65536
            airborne = airborne or not grounded
            actual = self.patrol.region_at(p['x'], p['y'], tolerance=4) if self.patrol else None
            if jump_never_launched(now - began, airborne, grounded, source, actual):
                self.keys(())
                raise MotionFailed('Jump did not launch; replan instead of steering on the ground.')
            good = grounded and abs(p['y'] - point[1]) <= 12 and (wanted is None or actual == wanted)
            progressed = airborne or abs(p['x'] - before['x']) > 16 or abs(p['y'] - before['y']) > 8
            stable = stable + 1 if good and progressed else 0
            flowing_landing = bool(good and side and (next_point is not None) and self.patrol and (self.patrol.region_at(*next_point, tolerance=4) == actual) and ((next_point[0] - p['x']) * sign > 9))
            if good and progressed:
                if flowing_landing:
                    ledge_flow = True
                else:
                    self.keys(())
            if stable >= 2:
                self.report['flowing_jump_landings'] = self.report.get('flowing_jump_landings', 0) + 1
                if side and next_point is not None and self.patrol and (self.patrol.region_at(*next_point, tolerance=4) == actual) and ((next_point[0] - p['x']) * sign > 9):
                    self.keys((side,))
                    return True
                self.keys(())
                return False
            if airborne and grounded and (wanted is not None) and (actual is not None) and (actual != wanted):
                from .hunt_motion import first_below
                region = self.patrol.regions[actual]
                exit_x = region['right'] + 12 if side == 'Right' else region['left'] - 12
                below = first_below(list(routes.footholds(self.map['foothold'])), exit_x, p['y'])
                safe = side and abs(exit_x - p['x']) <= self.args.jump_distance and (below is not None) and (0 < below - p['y'] <= 160) and (self.patrol.region_at(exit_x, below, tolerance=4) == wanted)
                if not safe:
                    raise MotionFailed('Jump landed on a different platform; replan from live position.')
                ledge_flow = True
                self.report['intermediate_ledge_flows'] = self.report.get('intermediate_ledge_flows', 0) + 1
        raise MotionFailed('Jump landing was not confirmed on the intended platform.')

    def execute(self, point, action, through=False, next_point=None):
        self.phase = action
        before = self.position()
        event = dict(action=action, target=list(point), start=[before['x'], before['y']], success=False)
        self.report['moves'].append(event)
        print('HUNT_MOVE ' + json.dumps(dict(event, success=None)), flush=True)
        preserve_movement = False
        learning_failure = False
        try:
            if action == 'walk':
                if through:
                    self.walk(point, through=True)
                else:
                    self.walk(point)
            elif action == 'portal':
                self.use_portal(point)
            elif action == 'step_down':
                self.flow_walkoff(point)
            elif action == 'drop':
                self.drop_to(point, before)
            elif action == 'jump':
                preserve_movement = self.jump_to(point, before, next_point)
            elif action.startswith('rope_jump:'):
                self.climb_and_jump_sideways(point, action)
            elif action.startswith('rope_transfer:'):
                self.transfer_ropes(point, action)
            elif action in ('climb', 'jump_climb'):
                direction = 'Up' if point[1] < before['y'] else 'Down'
                dropped = False
                floors = list(routes.footholds(self.map['foothold'])) if direction == 'Down' else []
                if direction == 'Down' and before.get('foothold_fields_agree') and (int(before.get('encoded_foothold', '0'), 16) >= 65536):
                    from .hunt_motion import drop_column
                    column = drop_column(floors, list(self.map.get('ladderRope', {}).values()), before, point, next_point[0] if next_point else None)
                    if column is not None:
                        blocked = any((('drop_surface', *(f[k] for k in ('x1', 'y1', 'x2', 'y2'))) in self.blocked for f in floors if abs(f['y1'] - before['y']) < 4))
                        if not blocked:
                            try:
                                live_before = self.position()
                                if abs(column[0] - live_before['x']) > 3:
                                    (column, live_before) = self.shift_for_drop(column, live_before)
                                self.drop_to(column, live_before)
                                event['executed_as'] = 'drop'
                                print('HUNT_DESCENT ' + json.dumps(dict(strategy='drop_instead_of_climb', target=list(column))), flush=True)
                                self.report['downward_climbs_replaced'] = self.report.get('downward_climbs_replaced', 0) + 1
                                dropped = True
                            except MotionFailed:
                                current = self.position()
                                if abs(current['y'] - before['y']) > 12 or int(current.get('encoded_foothold', '0'), 16) < 65536:
                                    raise
                if not dropped:
                    acquired = self.grab_rope(point, direction)
                    if isinstance(acquired, dict):
                        point = (acquired['x'], point[1])
                    self._rope_transition_active = True
                self.phase = action
                deadline = time.monotonic() + 7
                while not dropped and time.monotonic() < deadline:
                    p = self.tick((direction,))
                    if p and direction == 'Down' and (p['y'] - before['y'] > self.args.jump_height + 12) and (point[1] - p['y'] > 80):
                        from .hunt_motion import rope_exit
                        exit_point = rope_exit(floors, p, point, next_point[0] if next_point else None)
                        if exit_point:
                            self.pulse(('Right' if exit_point[0] > p['x'] else 'Left', 'space'), 0.12)
                            self.settle(exit_point, 4)
                            self.report['early_rope_exits'] = self.report.get('early_rope_exits', 0) + 1
                            print('HUNT_DESCENT ' + json.dumps(dict(strategy='early_rope_exit', target=list(exit_point))), flush=True)
                            dropped = True
                            break
                    if p and (direction == 'Up' and p['y'] <= point[1] + 3 or (direction == 'Down' and p['y'] >= point[1] - 3)):
                        break
                else:
                    if dropped:
                        pass
                    else:
                        raise MotionFailed('Ladder did not reach the planned height.')
                landing = point
                if direction == 'Down':
                    below = [f for f in routes.footholds(self.map['foothold']) if min(f['x1'], f['x2']) <= point[0] <= max(f['x1'], f['x2']) and 0 <= f['y1'] - point[1] <= self.args.jump_height]
                    if below:
                        landing = (point[0], min((f['y1'] for f in below)))
                if not dropped:
                    preserve_movement = self.finish_climb(landing, direction, next_point)
            else:
                raise MotionFailed(f'Unsupported movement: {action}')
            end = self.position()
            event.update(success=True, end=[end['x'], end['y']])
            preserve_movement = preserve_movement or through
            if action in ('portal', 'climb', 'jump_climb', 'drop'):
                self.combat.facing = None
        except PlatformReturnComplete:
            event.update(success=True, outcome='allowed ground reached; recovery route ended early')
            raise
        except RetargetNeeded as exc:
            event['error'] = str(exc)
            preserve_movement = self.pending_target is not None
            raise
        except BaseException as exc:
            learning_failure = isinstance(exc, MotionFailed)
            event['error'] = str(exc)
            raise
        finally:
            if self.movement_attempt is not None and (action in ('climb', 'jump_climb') or action.startswith('rope_jump:')):
                (trial, self.movement_attempt) = (self.movement_attempt, None)
                if event['success'] or learning_failure:
                    self.record_movement(trial['key'], trial['variant'], event['success'], time.monotonic() - trial['began'] - trial['walking'], details=trial['details'])
            if action in ('climb', 'jump_climb') or action.startswith(('rope_jump:', 'rope_transfer:')):
                self._rope_transition_active = False
            if action.startswith('rope_transfer:'):
                self.movement_attempt = None
            if self.inputs and (not preserve_movement):
                self.inputs.release()
            print('HUNT_MOVE_RESULT ' + json.dumps(event), flush=True)

    def spell_target_in_range(self, p, m):
        if m.get('_navigation_only'):
            return False
        if self.hunting_area and (not self.platform_returning):
            source = self.patrol.region_at(p['x'], p['y'], tolerance=4) if self.patrol else None
            if source not in self.hunting_area.allowed:
                return False
            if getattr(self.hunting_area, 'boundary', None) and (not self.hunting_area.contains(p['x'], p['y']) or not self.hunting_area.contains_point(m['a']['x'], m['a']['y'])):
                return False
        if getattr(self, 'mage_no_damage_until', {}).get(m.get('candidate_mob_id'), 0) > time.monotonic():
            return False
        return spell_in_range(p, m, getattr(self.args, 'attack_shape', 'Melee'), getattr(self.args, 'reach', 300), getattr(self.args, 'min_reach', 50))

    def target_priority(self, p, m):
        """A same-connected-platform target may be at most 15% farther away."""
        distance = math.dist((p['x'], p['y']), (m['a']['x'], m['a']['y']))
        if getattr(self.args, 'attack_shape', 'Melee') != 'Melee':
            return (-1 if self.target_in_attack_range(p, m) else 0, distance, 0)
        source = self.patrol.region_at(p['x'], p['y'], tolerance=4) if self.patrol else None
        same = source is not None and self.selection_region(m) == source
        return (distance * 100 / 115 if same else distance, 0 if same else 1, distance)

    def warrior_above_opportunity(self, p, m):
        style = self.hunting_style
        if not style.enabled or not self.patrol or (not m.get('candidate_mob_id')):
            return False
        allowed = self.hunting_area.allowed if self.hunting_area and (not self.platform_returning) else None
        return style.above_opportunity(p, m, self.patrol, allowed)

    def target_in_attack_range(self, p, m):
        if getattr(self.args, 'attack_shape', 'Melee') != 'Melee':
            return self.spell_target_in_range(p, m)
        if self.warrior_above_opportunity(p, m):
            return True
        source = self.patrol.region_at(p['x'], p['y'], tolerance=4) if self.patrol else None
        return source is not None and self.patrol.region_at(m['a']['x'], m['a']['y'], tolerance=12) == source and (abs(m['a']['x'] - p['x']) <= getattr(self.args, 'reach', 85)) and (abs(m['a']['y'] - p['y']) <= 12)

    def platform_target_allowed(self, p, m):
        if self.hunting_area and getattr(self.hunting_area, 'boundary', None) and (not self.platform_returning):
            if not self.hunting_area.contains_point(m['a']['x'], m['a']['y']):
                return False
        mage = getattr(self.args, 'attack_shape', 'Melee') != 'Melee'
        if mage and self.spell_target_in_range(p, m):
            return True
        if mage and (not m.get('_navigation_only')) and (self.local_spell_goal(p, m) is not None):
            return True
        if mage and self.selection_region(m) is None:
            return False
        if self.hunting_area and (not self.platform_returning):
            return self.selection_region(m) in self.hunting_area.allowed
        if self.spell_target_in_range(p, m) or self.warrior_above_opportunity(p, m):
            return True
        if not getattr(self.args, 'stay_on_platform', False) or self.platform_returning:
            return True
        source = self.patrol.region_at(p['x'], p['y'], tolerance=4) if self.patrol else None
        return source is not None and self.selection_region(m) == source

    def local_spell_goal(self, p, m):
        """A real standing point for a flying target, never a fabricated mob floor."""
        if m.get('_navigation_only') or getattr(self.args, 'attack_shape', 'Melee') == 'Melee' or (not self.patrol) or (not isinstance(self.patrol.regions, (list, tuple))):
            return None
        source = self.patrol.region_at(p['x'], p['y'], tolerance=4)
        if source is None:
            return None
        if self.hunting_area and (not self.platform_returning) and (source not in self.hunting_area.allowed):
            return None
        floors = self.patrol.regions[source]['floors']
        if self.hunting_area and getattr(self.hunting_area, 'boundary', None) and (not self.platform_returning):
            if not self.hunting_area.contains_point(m['a']['x'], m['a']['y']):
                return None
            region = self.hunting_area.walking_region(p)
            if region is None:
                return None
            margin = min(max(18, self.measured_run_speed * 0.2), (region['right'] - region['left']) / 3)
            floors = self.hunting_area.casting_floors(p, margin)
        return casting_position(p, m, floors, self.args.attack_shape, getattr(self.args, 'reach', 300), getattr(self.args, 'min_reach', 50))

    def routing_map(self):
        return self.hunting_area.map if self.hunting_area and (not self.platform_returning) else self.map

    def path(self, p, m):
        path = compact_walks(self.unrestricted_path(p, m), self.patrol)
        if self.hunting_area and (not self.platform_returning):
            self.hunting_area.validate_path((p['x'], p['y']), path)
        return path

    def unrestricted_path(self, p, m):
        if self.hunting_area and (not self.platform_returning) and (not self.platform_target_allowed(p, m)):
            raise ValueError('Target outside selected hunting area.')
        if self.spell_target_in_range(p, m) or self.warrior_above_opportunity(p, m):
            return []
        mage_target = getattr(self.args, 'attack_shape', 'Melee') != 'Melee' and (not m.get('_navigation_only'))
        flying_spell = mage_target and self.selection_region(m) is None
        cast_goal = self.local_spell_goal(p, m) if mage_target else None
        if flying_spell and cast_goal is None:
            raise ValueError('No safe casting position on current platform for airborne target.')
        if getattr(self.args, 'stay_on_platform', False) and (not self.platform_returning):
            if not self.platform_target_allowed(p, m):
                raise ValueError('Target outside connected platform.')
            return [(cast_goal or (m['a']['x'], m['a']['y']), 'walk')]
        self.blocked = {key for key in self.blocked if self.blocked_until.get(key, math.inf) > time.monotonic()}
        goal = cast_goal or (m['a']['x'], m['a']['y'])
        source_region = self.patrol.region_at(p['x'], p['y'], tolerance=4) if self.patrol else None
        target_region = self.patrol.region_at(*goal, tolerance=4) if self.patrol else None
        if target_region is None and self.patrol:
            pointer = int(m['a'].get('plain_foothold', '0'), 16)
            if pointer >= 65536:
                try:
                    shape = struct.unpack('<iiii', self.reader.read(pointer, 16))
                    if shape in getattr(self, 'shapes', set()) and shape[0] != shape[2] and (min(shape[0], shape[2]) <= goal[0] <= max(shape[0], shape[2])):
                        ground_y = shape[1] + (goal[0] - shape[0]) * (shape[3] - shape[1]) / (shape[2] - shape[0])
                        if abs(ground_y - goal[1]) <= 160:
                            goal = (goal[0], ground_y)
                            target_region = self.patrol.region_at(*goal, tolerance=4)
                except READ_ERRORS:
                    pass
        if source_region is not None:
            stale = [key for key in self.route_requests if key[0] != source_region]
            for old in stale:
                del self.route_requests[old]
            if stale:
                timing = self.report.setdefault('planning', {})
                timing['stale_routes_discarded'] = timing.get('stale_routes_discarded', 0) + len(stale)
        same_piece = not self.hunting_area or not getattr(self.hunting_area, 'boundary', None) or self.hunting_area.clipped.region_at(p['x'], p['y'], tolerance=4) == self.hunting_area.clipped.region_at(*goal, tolerance=4)
        if source_region is not None and source_region == target_region and same_piece and (not routes.local_portals(self.map) or math.dist((p['x'], p['y']), goal) <= 240):
            return [(goal, 'walk')]
        key = self.route_key(source_region, target_region, (p['x'], p['y']), goal)
        cached = self.route_cache.get(key)
        if cached and source_region is not None:
            path = list(cached[1])
            if path and path[-1][1] == 'walk':
                path[-1] = (goal, 'walk')
            self.report.setdefault('planning', {})['cache_hits'] = self.report.get('planning', {}).get('cache_hits', 0) + 1
            if len(cached) > 2 and cached[2]:
                planning = self.report.setdefault('planning', {})
                planning['prefetch_hits'] = planning.get('prefetch_hits', 0) + 1
            return path
        if self.scan_executor is not None and getattr(self.args, 'live', False):
            if self.route_failures.get(key, 0) > time.monotonic():
                raise ValueError('Route temporarily unavailable.')
            if self.route_future is None or self.route_future[0] != key:
                if len(self.route_requests) < 64:
                    self.route_requests[key] = ((p['x'], p['y']), goal)
                    request = self.route_requests.pop(key)
                    self.route_requests = {key: request, **self.route_requests}
            self.start_requested_route()
            raise RoutePending('Route is being prepared in the background.')
        path = compact_walks(routes.plan(self.routing_map(), (p['x'], p['y']), goal, dict(jump_height=self.args.jump_height, jump_distance=self.args.jump_distance, jump_anchor_search=True, continuous_slopes=True, blocked_moves=self.blocked)))
        if len(self.route_cache) >= 512:
            self.route_cache.clear()
        self.route_cache[key] = (time.monotonic(), path)
        return path

    def route_key(self, source, target, position=None, goal=None):
        key = (source, target, tuple(sorted(self.blocked)), self.args.jump_height, self.args.jump_distance)
        if self.hunting_area:
            key += (('area', tuple(sorted(self.hunting_area.allowed)), self.platform_returning),)
        if routes.local_portals(self.map) and (source == target or target is None) and (position is not None) and (goal is not None):
            key += (tuple((round(v / 128) for v in (*position, *goal))),)
        return key

    def start_requested_route(self):
        if self.scan_executor is None or self.route_future is not None:
            return
        while self.route_requests:
            (key, (source, goal)) = next(iter(self.route_requests.items()))
            del self.route_requests[key]
            if self.patrol and self.last_p:
                current = self.patrol.region_at(self.last_p['x'], self.last_p['y'], tolerance=4)
                if current is not None and key[0] != current:
                    continue
            if key[2] != tuple(sorted(self.blocked)) or self.route_failures.get(key, 0) > time.monotonic():
                continue
            limits = dict(jump_height=self.args.jump_height, jump_distance=self.args.jump_distance, jump_anchor_search=True, blocked_moves=set(self.blocked))
            self.route_future = (key, self.scan_executor.submit(hunt_background.plan, self.routing_map(), source, goal, limits))
            break

    def prepare_next_route(self, p, current_obj):
        """Refresh the next candidate during combat without taking movement input."""
        if not self.patrol or time.monotonic() - self.last_prefetch < 0.25:
            return
        self.last_prefetch = time.monotonic()
        if getattr(self.args, 'efficient_targeting', False):
            chosen = self.choose(p, exclude=current_obj)
            self.report.setdefault('planning', {})['next_candidate'] = dict(object=hex(chosen[1]), id=chosen[2]['candidate_mob_id'], reason='efficiency_lookahead') if chosen else None
            return
        source = self.patrol.region_at(p['x'], p['y'], tolerance=4)
        if source is None:
            return
        candidates = []
        for obj in self.objects:
            if obj == current_obj:
                continue
            try:
                mob = self.mob(obj) if getattr(self.args, 'attack_shape', 'Melee') == 'Melee' else self.candidate_mob(obj)
                if self.target_retry_until.get((obj, mob['candidate_mob_id']), 0) > time.monotonic() or has_death_markers(self.reader.read(obj, 2816)):
                    continue
                target = self.selection_region(mob)
                if not self.platform_target_allowed(p, mob):
                    continue
                if target is None:
                    continue
                goal = (mob['a']['x'], mob['a']['y'])
                key = self.route_key(source, target, (p['x'], p['y']), goal)
                if self.route_failures.get(key, 0) > time.monotonic():
                    continue
                candidates.append((self.target_priority(p, mob), math.dist((p['x'], p['y']), goal), obj, mob, target, key, goal))
            except READ_ERRORS:
                continue
        planning = self.report.setdefault('planning', {})
        planning['lookahead_updates'] = planning.get('lookahead_updates', 0) + 1
        if not candidates:
            planning['next_candidate'] = None
            return
        (_, distance, obj, mob, target, key, goal) = min(candidates, key=lambda c: c[:3])
        planning['next_candidate'] = dict(object=hex(obj), id=mob['candidate_mob_id'], source_region=source, target_region=target, distance=round(distance, 2), reason='nearest_on_current_platform' if target == source else 'nearest_other_platform', updated_s=round(time.monotonic() - self.began, 3))
        if self.scan_executor is None or self.route_future is not None or key in self.route_cache or (source == target and (not routes.local_portals(self.map))):
            return
        limits = dict(jump_height=self.args.jump_height, jump_distance=self.args.jump_distance, jump_anchor_search=True, blocked_moves=set(self.blocked))
        future = self.scan_executor.submit(hunt_background.plan, self.routing_map(), (p['x'], p['y']), goal, limits)
        self.route_future = (key, future)

    def selection_region(self, mob):
        if not self.patrol:
            return None
        (x, y) = (mob['a']['x'], mob['a']['y'])
        region = self.patrol.region_at(x, y, tolerance=4)
        if region is not None:
            return region
        pointer = int(mob['a'].get('plain_foothold', '0'), 16)
        if pointer >= 65536:
            try:
                shape = struct.unpack('<iiii', self.reader.read(pointer, 16))
                if shape in getattr(self, 'shapes', set()) and shape[0] != shape[2] and (min(shape[0], shape[2]) <= x <= max(shape[0], shape[2])):
                    ground_y = shape[1] + (x - shape[0]) * (shape[3] - shape[1]) / (shape[2] - shape[0])
                    if abs(ground_y - y) <= 160:
                        return self.patrol.region_at(x, ground_y, tolerance=4)
            except READ_ERRORS:
                pass
        return None

    def pending_route_expired(self, obj, mob):
        if not hasattr(self, '_route_wait_started'):
            self._route_wait_started = {}
        now = time.monotonic()
        identity = (obj, mob['candidate_mob_id'])
        self._route_wait_started = {k: v for (k, v) in self._route_wait_started.items() if now - v < 10}
        if route_wait_expired(self._route_wait_started, identity, now):
            self.target_retry_until[identity] = now + 2
            return True
        return False

    def choose(self, p, exclude=None):
        began = time.perf_counter()
        skipped = []
        self.engagement_wait = False
        self.engaged = self.suspended_target = None

        def finish(value, reason):
            timing = self.report.setdefault('planning', {})
            timing['last_selection_ms'] = round((time.perf_counter() - began) * 1000, 2)
            timing['selection_count'] = timing.get('selection_count', 0) + 1
            timing['selection_reason'] = reason
            timing['closest_skipped'] = skipped[:5]
            return value
        candidates = []
        detection = dict(candidates=len(self.objects), live=0, other_platform=0, unreadable=0, rejected_samples=[])
        source = self.patrol.region_at(p['x'], p['y'], tolerance=4) if self.patrol else None
        for obj in self.objects:
            if obj == exclude:
                continue
            try:
                m = self.mob(obj)
                if has_death_markers(self.reader.read(obj, 2816)):
                    continue
                detection['live'] += 1
                if not self.platform_target_allowed(p, m):
                    detection['other_platform'] += 1
                    if len(detection['rejected_samples']) < 5:
                        detection['rejected_samples'].append(dict(object=hex(obj), x=m['a']['x'], y=m['a']['y'], reason='no_allowed_casting_position' if getattr(self.args, 'attack_shape', 'Melee') != 'Melee' else 'outside_connected_platform', region=self.selection_region(m)))
                    continue
                if self.target_retry_until.get((obj, m['candidate_mob_id']), 0) > time.monotonic() and (not self.target_in_attack_range(p, m)):
                    continue
                distance = math.dist((p['x'], p['y']), (m['a']['x'], m['a']['y']))
                platform_rank = self.target_priority(p, m)
                candidates.append((platform_rank, distance, obj, m))
            except READ_ERRORS as exc:
                detection['unreadable'] += 1
                if len(detection['rejected_samples']) < 5:
                    detection['rejected_samples'].append(dict(object=hex(obj), reason=str(exc)[:160]))
                continue
        self.report['monster_detection'] = detection
        immediate = [c for c in candidates if self.immediate_melee_range(p, c[3])]
        if immediate:
            (_, distance, obj, mob) = min(immediate, key=lambda c: (c[1], c[2]))
            return finish((0, obj, mob, []), 'closest_inside_melee_hitbox')
        if getattr(self.args, 'efficient_targeting', False) and candidates:
            return self.choose_efficient(p, candidates, finish)
        for (_, distance, obj, m) in sorted(candidates, key=lambda c: (c[0], c[1], c[2])):
            try:
                path = [] if getattr(self.args, 'attack_shape', 'Melee') == 'Melee' and self.target_in_attack_range(p, m) else self.path(p, m)
                source = self.patrol.region_at(p['x'], p['y'], tolerance=4) if self.patrol else None
                target = self.selection_region(m)
                reason = 'nearest_on_current_platform' if source is not None and source == target else 'nearest_reachable_monster'
                return finish((self.route_cost(p, path), obj, m, path), reason)
            except RoutePending:
                if self.pending_route_expired(obj, m):
                    continue
                skipped.append(dict(id=m['candidate_mob_id'], distance=round(distance, 2), reason='route_pending'))
                self.engagement_wait = True
                return finish(None, 'wait_for_closest_monster_route')
            except READ_ERRORS as exc:
                skipped.append(dict(id=m['candidate_mob_id'], distance=round(distance, 2), reason=str(exc)[:160]))
                continue
        return finish(None, 'no_ready_reachable_monster')

    def choose_efficient(self, p, candidates, finish):
        now = time.monotonic()
        candidates = sorted(candidates, key=lambda c: (c[0], c[1], c[2]))[:96]
        if self.monster_reader is not None and now - self.efficiency_scan_at >= 0.25:
            self.efficiency_scan_at = now
            for offset in range(min(4, len(candidates))):
                (_, _, obj, mob) = candidates[(self.efficiency_scan_cursor + offset) % len(candidates)]
                try:
                    self.efficiency.observe(obj, mob['candidate_mob_id'], self.monster_reader.read(obj, mob), now)
                except READ_ERRORS:
                    pass
            self.efficiency_scan_cursor = (self.efficiency_scan_cursor + 4) % len(candidates)
        speed = max(50, min(400, self.measured_run_speed))
        rows = []
        source = self.patrol.region_at(p['x'], p['y'], tolerance=4) if self.patrol else None
        for (_, distance, obj, mob) in candidates:
            (kill, exp, hp) = self.efficiency.stats(obj, mob, now)
            region = self.selection_region(mob)
            rows.append(dict(obj=obj, mob=mob, region=region, xy=(mob['a']['x'], mob['a']['y']), kill=kill, exp=exp, travel=max(0, distance - self.args.reach) / speed + (3 if region != source else 0)))
        shortlist = self.efficiency.rank(rows, speed, self.args.reach)[:8]
        active = self.navigation_target or self.cycle_target
        if active and all((r['obj'] != active['obj'] for r in shortlist)):
            shortlist += [r for r in rows if r['obj'] == active['obj']]
        ready = []
        pending = 0
        for row in shortlist:
            try:
                mob = row['mob']
                path = [] if self.target_in_attack_range(p, mob) else self.path(p, mob)
                ready.append(dict(row, path=path, travel=self.route_cost(p, path)))
            except RoutePending:
                if not self.pending_route_expired(row['obj'], row['mob']):
                    pending += 1
            except READ_ERRORS:
                continue
        ranked = self.efficiency.rank(ready, speed, self.args.reach)
        self.efficiency_scores = {r['obj']: r['rate'] for r in ranked}
        self.report.setdefault('planning', {})['efficiency'] = dict(mode=ranked[0]['unit'] if ranked else 'estimated_kills_per_second', pending_routes=pending, candidates=[dict(object=hex(r['obj']), rate=round(r['rate'], 4), travel_seconds=round(r['travel'], 2), kill_seconds=round(r['kill'], 2), chain=[hex(o) for o in r['chain']]) for r in ranked])
        if not ranked:
            self.engagement_wait = bool(pending)
            return finish(None, 'efficiency_routes_pending' if pending else 'no_ready_reachable_monster')
        best = ranked[0]
        return finish((best['travel'], best['obj'], best['mob'], best['path']), 'best_estimated_kill_chain')

    def route_cost(self, p, path):
        (cost, previous) = (0, (p['x'], p['y']))
        walking_speed = max(50, min(400, self.measured_run_speed)) if getattr(self.args, 'efficient_targeting', False) else 160
        for (index, (point, action)) in enumerate(path):
            if action.startswith('rope_transfer:'):
                spec = json.loads(action.split(':', 1)[1])
                cost += 1.8 + (abs(previous[1] - spec['launch_y']) + abs(spec['catch_y'] - spec['exit_y'])) / 90 + abs(point[0] - spec['target'][0]) / walking_speed
                previous = point
                continue
            travel = math.dist(previous, point)
            if index == len(path) - 1 and action == 'walk':
                travel = max(0, travel - self.args.reach)
            cost += 0.6 if action == 'portal' else travel / (90 if 'climb' in action else walking_speed) + (0.7 if action in ('jump', 'drop', 'jump_climb') else 0)
            previous = point
        return cost

    def recover_rope_transfer(self, rope, p):
        """Startup/recovery may begin on a hanging rope, without a floor node."""
        from .rope_routes import rope_transfer_edges
        data = self.routing_map()
        floors = list(routes.footholds(data['foothold']))
        source_key = next((key for (key, r) in data.get('ladderRope', {}).items() if r is rope or all((abs(r[k] - rope[k]) < 1 for k in ('x', 'y1', 'y2')))), None)
        if source_key is None:
            return False
        options = []
        virtual_y = rope['y2'] + min(40, getattr(self.args, 'jump_height', 78))
        virtual = dict(x1=rope['x'] - 20, x2=rope['x'] + 20, y1=virtual_y, y2=virtual_y)
        for edge in rope_transfer_edges(data, floors + [virtual], getattr(self.args, 'jump_height', 78), getattr(self.args, 'jump_distance', 120)):
            if edge['source_rope'] != source_key or edge['target_index'] >= len(floors):
                continue
            if self.hunting_area and (not self.platform_returning) and (not self.hunting_area.contains(*edge['landing'])):
                continue
            options.append(edge)
        if not options:
            return False
        chosen = min(options, key=lambda edge: (max(0, edge['landing'][1] - p['y']), abs(p['y'] - edge['spec']['exit_y']) + abs(edge['landing'][0] - p['x'])))
        prior = getattr(self, '_rope_transition_active', False)
        self._rope_transition_active = True
        try:
            self.phase = 'rope_recovery_verify'
            previous = p
            for _ in range(2):
                sample = self.tick(('Up',))
                if not sample:
                    raise MotionFailed('Source rope recovery snapshot unavailable.')
                airborne = int(sample.get('encoded_foothold', '0'), 16) < 65536
                at_top = abs(sample['y'] - rope['y1']) <= 3
                if not airborne or abs(sample['x'] - rope['x']) > 1.5 or abs(sample['x'] - previous['x']) > 0.75 or (not (sample['y'] < previous['y'] - 0.5 or (at_top and abs(sample['y'] - previous['y']) <= 0.75))):
                    raise MotionFailed('Current rope could not be confirmed for recovery transfer.')
                previous = sample
            self.keys(())
            self.transfer_ropes(chosen['landing'], chosen['action'], source_acquired=rope)
            landed = self.position()
            if not landed.get('foothold_fields_agree') or int(landed.get('encoded_foothold', '0'), 16) < 65536:
                raise MotionFailed('Recovery transfer did not finish on a confirmed platform.')
            self.report['recovery_rope_transfers'] = self.report.get('recovery_rope_transfers', 0) + 1
            return True
        finally:
            self._rope_transition_active = prior
            self.movement_attempt = None

    def recover_ground(self):
        self.phase = 'recover'
        p = self.position()
        if p['foothold_fields_agree'] and int(p['encoded_foothold'], 16) >= 65536:
            return self.settle()
        rope = next((r for r in self.map.get('ladderRope', {}).values() if abs(r['x'] - p['x']) <= 8 and r['y1'] - 8 <= p['y'] <= r['y2'] + 8), None)
        if rope is None:
            self.keys()
            stationary = self.tick(())
            if stationary and abs(stationary['x'] - p['x']) < 0.75 and (abs(stationary['y'] - p['y']) < 0.75) and (int(stationary.get('encoded_foothold', '0x0'), 16) < 65536):
                candidates = [r for r in self.map.get('ladderRope', {}).values() if abs(r['x'] - p['x']) <= 120 and r['y1'] - 8 <= p['y'] <= r['y2'] + 8]
                if candidates:
                    candidate = min(candidates, key=lambda r: abs(r['x'] - p['x']))
                    previous = stationary
                    progress = 0
                    for _ in range(8):
                        sample = self.tick(('Up',))
                        if not sample:
                            continue
                        valid = abs(sample['x'] - previous['x']) < 0.75 and sample['y'] < previous['y'] - 0.5 and (int(sample.get('encoded_foothold', '0x0'), 16) < 65536)
                        progress = progress + 1 if valid else 0
                        previous = sample
                        if progress >= 3:
                            from .rope_navigation import remember_column
                            remember_column(self.map, candidate, sample['x'])
                            rope = candidate
                            self.route_cache.clear()
                            self.route_requests.clear()
                            self.route_failures.clear()
                            if self.route_future is not None:
                                self.route_future[1].cancel()
                                self.route_future = None
                            self.report['recovered_shifted_rope'] = dict(x=sample['x'], y=sample['y'])
                            break
                    self.keys()
        if rope:
            from .hunt_motion import height
            floors = list(routes.footholds(self.routing_map()['foothold']))
            top_exit = any(((y := height(f, rope['x'] + dx)) is not None and -getattr(self.args, 'jump_height', 78) + 8 <= y - rope['y1'] <= 40 for dx in (-32, 32) for f in floors))
            if not top_exit and self.recover_rope_transfer(rope, p):
                return self.position()
            if abs(p['y'] - rope['y1']) <= 16:
                dismounted = self.dismount_rope_top(rope, (rope['x'], rope['y1']))
                if dismounted is not None:
                    return self.position()
            deadline = time.monotonic() + 7
            while time.monotonic() < deadline:
                p = self.tick(('Up',))
                if p and abs(p['y'] - rope['y1']) <= 8:
                    dismounted = self.dismount_rope_top(rope, (rope['x'], rope['y1']))
                    if dismounted is not None:
                        return self.position()
                    if p['foothold_fields_agree'] and int(p['encoded_foothold'], 16) >= 65536:
                        self.keys()
                        return self.settle()
            self.keys()
            raise MotionFailed('Could not recover from rope to upper platform.')
        return self.settle(timeout=4)

    def follow(self, path, combat=False):
        if self.hunting_area and (not self.platform_returning):
            current = self.position()
            try:
                self.hunting_area.validate_path((current['x'], current['y']), path)
            except ValueError as exc:
                raise MotionFailed(str(exc)) from exc
        if getattr(self.args, 'stay_on_platform', False) and (not self.platform_returning) and any((action != 'walk' for (_, action) in path)):
            raise MotionFailed('Platform-only hunting forbids platform transitions.')
        from .rope_routes import direct_rope_approaches
        current = self.position()
        path = direct_rope_approaches(path, (current['x'], current['y']), list(self.map['ladderRope'].values()), self.args.jump_height, self.args.jump_distance)
        path = compact_walks(path, self.patrol)
        for (index, (point, action)) in enumerate(path):
            if combat and index == len(path) - 1 and (action == 'walk'):
                self.phase = 'combat'
                continue
            elif self.patrol and action == 'walk' and (index + 1 < len(path)) and (path[index + 1][1] in ('jump', 'drop', 'step_down')):
                try:
                    adapted = self.approach_transition(point, path[index + 1][0], path[index + 1][1])
                except MotionFailed as exc:
                    trial = self.pending_jump_learning
                    if path[index + 1][1] == 'jump' and trial is not None:
                        self.record_movement(trial['key'], trial['variant'], False, time.monotonic() - trial['began'] - trial.get('common_walk', 0), details=dict(reason=str(exc)))
                        self.pending_jump_learning = None
                    live = self.position()
                    self.report.setdefault('moves', []).append(dict(action=path[index + 1][1], target=list(path[index + 1][0]), start=[live['x'], live['y']], success=False, error=str(exc)))
                    raise
                if adapted is not None:
                    path[index + 1] = adapted
            elif action == 'walk' and index + 1 < len(path) and (path[index + 1][1] == 'jump'):
                landing = path[index + 1][0]
                adapted = self.live_launch(point, landing)
                if adapted is not None:
                    path[index + 1] = (adapted, 'jump')
                elif not self.run_to_launch(point, landing):
                    self.execute(point, action)
            elif action == 'walk' and index + 1 < len(path) and path[index + 1][1].startswith(('rope_jump:', 'rope_transfer:')):
                continue
            elif action == 'walk' and index + 1 < len(path) and (path[index + 1][1] in ('climb', 'jump_climb')):
                continue
            elif action == 'walk' and index + 1 < len(path) and (path[index + 1][1] in ('drop', 'step_down')):
                adapted = self.live_drop(point, path[index + 1][0])
                if adapted is not None:
                    path[index + 1] = (adapted, 'drop')
                else:
                    self.execute(point, action)
            elif action == 'walk' and index + 1 < len(path) and (path[index + 1][1] == 'walk'):
                p = self.position()
                through = (point[0] - p['x']) * (path[index + 1][0][0] - point[0]) > 0
                if through:
                    self.execute(point, action, through=True)
                else:
                    self.execute(point, action)
            elif action in ('climb', 'jump_climb') and index + 1 < len(path) and (path[index + 1][1] == 'walk'):
                self.execute(point, action, next_point=path[index + 1][0])
            else:
                self.execute(point, action)

    def vertical_launch(self, launch, landing):
        """Use the current column when both platforms share a safe jump window."""
        if not self.patrol or abs(launch[0] - landing[0]) > 8:
            return None
        p = self.position()
        if not p['foothold_fields_agree'] or abs(p['y'] - launch[1]) > 6:
            return None
        source = self.patrol.region_at(p['x'], p['y'], tolerance=4)
        if source != self.patrol.region_at(*launch, tolerance=4):
            return None
        target = self.patrol.region_at(*landing, tolerance=4)
        if target is None:
            return None
        region = self.patrol.regions[target]
        if not region['left'] + 12 <= p['x'] <= region['right'] - 12:
            return None
        for f in region['floors']:
            if min(f['x1'], f['x2']) <= p['x'] <= max(f['x1'], f['x2']):
                y = f['y1'] + (p['x'] - f['x1']) * (f['y2'] - f['y1']) / (f['x2'] - f['x1'])
                if abs(y - landing[1]) <= 3:
                    self.report['adapted_vertical_jumps'] = self.report.get('adapted_vertical_jumps', 0) + 1
                    return (p['x'], landing[1])
        return None

    def live_launch(self, launch, landing):
        adapted = self.vertical_launch(launch, landing)
        if adapted is not None or not self.patrol:
            return adapted
        p = self.position()
        rise = p['y'] - landing[1]
        if not p['foothold_fields_agree'] or not (abs(rise) <= 3 or 12 <= rise <= self.args.jump_height):
            return None
        if self.patrol.region_at(p['x'], p['y'], tolerance=4) != self.patrol.region_at(*launch, tolerance=4):
            return None
        target = self.patrol.region_at(*landing, tolerance=4)
        if target is None:
            return None
        learned = self.jump_learning_plan(p, landing)
        scale = JUMP_VARIANTS[learned['variant']] if learned else 1.0
        if abs(rise) <= 3:
            source = self.patrol.region_at(p['x'], p['y'], tolerance=4)
            windows = transition_windows(self.patrol, source, target, p['y'], landing[1], 'jump', self.args.jump_height, self.args.jump_distance, scale)
            if not any((lo <= p['x'] <= hi for (lo, hi) in windows)):
                return None
        options = []
        for f in self.patrol.regions[target]['floors']:
            (lo, hi) = sorted((f['x1'], f['x2']))
            margin = min(12, (hi - lo) / 3)
            x = min(max(p['x'], lo + margin), hi - margin)
            y = f['y1'] + (x - f['x1']) * (f['y2'] - f['y1']) / (f['x2'] - f['x1'])
            actual_rise = p['y'] - y
            if abs(y - landing[1]) <= 12 and (abs(actual_rise) <= 3 or 12 <= actual_rise <= self.args.jump_height) and (not self.hunting_area or not getattr(self.hunting_area, 'boundary', None) or self.hunting_area.contains(x, y)) and (abs(x - p['x']) <= jump_reach(self.args.jump_height, actual_rise, self.args.jump_distance) * scale):
                options.append((abs(x - p['x']), x, y))
        if options:
            self.report['adapted_live_jumps'] = self.report.get('adapted_live_jumps', 0) + 1
            best = min(options)
            return (best[1], best[2])
        return None

    def live_drop(self, launch, landing):
        """Drop from the current column if it lands on the intended first floor."""
        if not self.patrol:
            return None
        p = self.position()
        if not p['foothold_fields_agree'] or landing[1] - p['y'] < 12:
            return None
        source = self.patrol.region_at(p['x'], p['y'], tolerance=4)
        planned_source = self.patrol.region_at(*launch, tolerance=4)
        if source is None or source != planned_source:
            return None
        target = self.patrol.region_at(*landing, tolerance=4)
        if target is None:
            return None
        region = self.patrol.regions[target]
        inset = min(12, (region['right'] - region['left']) / 3)
        if not region['left'] + inset <= p['x'] <= region['right'] - inset:
            return None
        source = self.patrol.region_at(p['x'], p['y'], tolerance=4)
        if ('drop', round(p['x']), round(landing[1])) in self.blocked:
            return None
        if source is not None:
            source_region = next((r for r in self.patrol.regions if r['id'] == source))
            if any((('drop_surface', *(f[k] for k in ('x1', 'y1', 'x2', 'y2'))) in self.blocked for f in source_region['floors'])):
                return None
        ropes = list(self.map.get('ladderRope', {}).values())
        if any((abs(p['x'] - r['x']) < 18 and r['y1'] - 12 <= p['y'] <= r['y2'] + 12 for r in ropes)):
            from .hunt_motion import drop_column
            floors = list(routes.footholds(self.map['foothold']))
            column = drop_column(floors, ropes, p, (p['x'], landing[1]))
            if column is None:
                return None
            if abs(column[0] - p['x']) > 3:
                sign = 1 if column[0] > p['x'] else -1
                projected = dict(p, x=column[0] + sign * 18)
                safe = drop_column(floors, ropes, projected, (projected['x'], landing[1]))
                if safe is None or abs(safe[0] - projected['x']) > 1:
                    return None
        below = []
        for f in routes.footholds(self.map['foothold']):
            if min(f['x1'], f['x2']) <= p['x'] <= max(f['x1'], f['x2']):
                y = f['y1'] + (p['x'] - f['x1']) * (f['y2'] - f['y1']) / (f['x2'] - f['x1'])
                if y > p['y'] + 8:
                    below.append(y)
        if below and self.patrol.region_at(p['x'], min(below), tolerance=4) == target:
            self.report['adapted_live_drops'] = self.report.get('adapted_live_drops', 0) + 1
            return (p['x'], min(below))
        return None

    def fight_target(self, obj, selected):
        self.phase = 'combat'
        self.cycle_target = dict(obj=obj, identity=selected)
        controller = self.combat
        controller.walk_anchor = None
        controller.previous_mob = None
        controller.previous_position = None
        controller.lead_active = False
        controller.pursuit_range = None
        controller.spacing_move = None
        controller.spell_positioning = False
        controller.spell_cast_goal = None
        cast_progress = CastProgress()
        until = time.monotonic() + 45
        while time.monotonic() < until:
            p = self.position()
            try:
                m = self.mob(obj)
            except READ_ERRORS:
                return 'tracking lost; kill unconfirmed'
            if not same_identity(selected, m):
                if self.engaged and self.engaged['obj'] == obj:
                    self.engaged = None
                return 'identity changed; kill unconfirmed'
            if has_death_markers(self.reader.read(obj, 2816)):
                if self.engaged and self.engaged['obj'] == obj:
                    self.engaged = None
                return 'lifecycle/death marker observed'
            style = self.hunting_style
            if style.enabled:
                if self.hunting_area and self.selection_region(m) not in self.hunting_area.allowed and (not style.active):
                    return 'target left selected hunting area; replan'
                ready = False
                try:
                    animation = read_animation(self.reader, self.actor)
                    ready = self.scheduler.ready(time.monotonic(), animation) if self.scheduler else animation is not None and animation.action == -1
                except READ_ERRORS:
                    pass
                allowed = self.hunting_area.allowed if self.hunting_area and (not self.platform_returning) else None
                if ready and (not style.active) and self.warrior_skills.rush_followup and self.target_in_attack_range(p, m):
                    self.refresh_monster_combat(obj, m)
                    direction = 'Right' if m['a']['x'] > p['x'] else 'Left'
                    if self.combat.facing != direction:
                        self.tick((direction,))
                    else:
                        self.tick((), True)
                    continue
                if ready and (not style.active) and self.scheduler and (getattr(self.args, 'hunting_style', 'Auto') == 'Warrior') and (getattr(self.args, 'rush_enabled', False) or getattr(self.args, 'final_attack_enabled', False)):
                    self.refresh_monster_combat(obj, m)
                    special = self.warrior_skill_choice(p, m, allowed)
                    if special:
                        direction = 'Right' if special['sign'] > 0 else 'Left'
                        if self.combat.facing != direction or time.monotonic() - self.combat.face_since < 0.12:
                            self.tick((direction,))
                        else:
                            self.tick((), True, combat_skill=special)
                        continue
                try:
                    jump = style.step(time.monotonic(), p, m, self.patrol, ready, allowed)
                except ValueError as exc:
                    raise MotionFailed(str(exc)) from exc
                if jump is not None:
                    self.phase = 'warrior_jump' if style.active else 'combat'
                    self.refresh_monster_combat(obj, m)
                    requested_at = time.monotonic()
                    applied = self.tick(jump['keys'], jump['attack'])
                    if jump['state'] in ('launch', 'travel_launch'):
                        self.report['warrior_jump_launches'] = self.report.get('warrior_jump_launches', 0) + 1
                    if jump['attack'] and applied and self.last_attack_sent:
                        style.sent()
                        self.report.setdefault('warrior_jump_attacks', []).append(dict(target_id=m['candidate_mob_id'], x=applied['x'], y=applied['y'], target_x=m['a']['x'], target_y=m['a']['y'], airborne=int(applied.get('encoded_foothold', '0'), 16) < 65536, attack_delay_ms=round((requested_at - style.active['began']) * 1000), t=round(time.monotonic() - self.began, 3)))
                        del self.report['warrior_jump_attacks'][:-500]
                    continue
                self.phase = 'combat'
            if not p['foothold_fields_agree'] or int(p['encoded_foothold'], 16) < 65536:
                self.tick()
                continue
            if self.hunting_area and (not self.platform_target_allowed(p, m)):
                self.engaged = None
                return 'target left selected hunting area; replan'
            spell_ready = self.spell_target_in_range(p, m)
            melee_ready = self.immediate_melee_range(p, m)
            source = self.patrol.region_at(p['x'], p['y'], tolerance=4) if self.patrol else None
            if not spell_ready and (not melee_ready):
                if self.patrol:
                    source = self.patrol.region_at(p['x'], p['y'], tolerance=4)
                    destination = self.selection_region(m)
                    if abs(m['a']['y'] - p['y']) > 12 and self.target_jump_pending(obj, m, selected):
                        self.phase = 'combat_airborne'
                        try:
                            self.tick()
                        finally:
                            self.phase = 'combat'
                        continue
                    if (source is None or source != destination) and (not (getattr(self.args, 'attack_shape', 'Melee') != 'Melee' and self.local_spell_goal(p, m) is not None)):
                        return 'target requires route; replan'
                else:
                    if abs(m['a']['y'] - p['y']) > 12:
                        return 'target changed platform; replan'
                    ground = struct.unpack('<iiii', self.reader.read(int(p['encoded_foothold'], 16), 16))
                    target_ground = struct.unpack('<iiii', self.reader.read(int(m['a']['plain_foothold'], 16), 16))
                    if abs(ground[1] - target_ground[1]) > 3:
                        return 'target requires route; replan'
            reason = self.navigation_opportunity(p)
            if reason:
                return reason
            self.refresh_monster_combat(obj, m)
            if getattr(self.args, 'attack_shape', 'Melee') != 'Melee' and self.monster_tactics:
                observation = self.monster_tactics.current
                now = time.monotonic()
                hp = observation.get('hp_percent') if observation and observation.get('identity') == (obj, m['candidate_mob_id']) and (now - observation.get('at', 0) <= 0.5) else None
                if cast_progress.observe(hp, now):
                    self.target_retry_until[obj, m['candidate_mob_id']] = now + 5
                    self.mage_no_damage_until = getattr(self, 'mage_no_damage_until', {})
                    self.mage_no_damage_until[m['candidate_mob_id']] = now + 5
                    self.engaged = None
                    return 'Repeated casts without observed HP reduction; reposition or choose another target'
            self.prepare_next_route(p, obj)
            previous_attack = controller.last_attack
            reach = controller.reach
            spacing = controller.min_spacing
            vertical = abs(m['a']['y'] - p['y'])
            mage = getattr(self.args, 'attack_shape', 'Melee') != 'Melee'
            if mage:
                cast_min = spell_cast_spacing(p, m, self.args.attack_shape, reach, spacing)
                if cast_min is not None:
                    controller.min_spacing = cast_min
                if not spell_ready and (cast_min is None or vertical > 12):
                    controller.reach = 0
                    controller.min_spacing = 0
            if vertical > 12 and (not spell_ready) and (not mage):
                controller.reach = min(reach, 12 * abs(m['a']['x'] - p['x']) / vertical)
                controller.min_spacing = 0
            try:
                bounds = None
                if self.patrol:
                    region = next((r for r in self.patrol.regions if r['id'] == source), None)
                    if region:
                        bounds = (region['left'] + 6, region['right'] - 6)
                    if self.hunting_area and getattr(self.hunting_area, 'boundary', None):
                        limited = self.hunting_area.walking_region(p)
                        if limited:
                            margin = min(max(18, self.measured_run_speed * 0.2), (limited['right'] - limited['left']) / 3)
                            bounds = (limited['left'] + margin, limited['right'] - margin)
                pursuit_x = m['a']['x']
                if mage and self.patrol:
                    region = next((r for r in self.patrol.regions if r['id'] == source), None)
                    floors = region.get('floors', []) if region else []
                    goal = getattr(controller, 'spell_cast_goal', None)
                    if goal and (not spell_in_range(dict(x=goal[0], y=goal[1]), m, self.args.attack_shape, reach, spacing)):
                        goal = None
                    if floors and (not spell_ready) and (goal is None):
                        goal = casting_position(p, m, floors, self.args.attack_shape, reach, spacing)
                        if goal is None:
                            self.target_retry_until[obj, m['candidate_mob_id']] = time.monotonic() + 3
                            return 'No casting position on current surface; choose another target'
                    if goal and abs(goal[0] - p['x']) <= 8 and spell_ready:
                        goal = None
                    controller.spell_cast_goal = goal
                    if goal:
                        pursuit_x = goal[0]
                        controller.reach = 0
                        controller.min_spacing = 0
                try:
                    action = controller.step(time.monotonic(), p['x'], pursuit_x, bounds=bounds)
                except RuntimeError as exc:
                    if 'Walking made no progress' in str(exc) or 'No casting position' in str(exc):
                        raise MotionFailed(str(exc)) from exc
                    raise
            finally:
                controller.reach = reach
                controller.min_spacing = spacing
            if vertical > 12 and (not spell_ready):
                if action['attack']:
                    controller.last_attack = previous_attack
                action['attack'] = False
            if getattr(self.args, 'attack_shape', 'Melee') != 'Melee' and (not spell_ready):
                action['attack'] = False
            applied = self.tick((action['move'],) if action['move'] else (), action['attack'])
            if action['attack'] and (not applied or not self.last_attack_sent):
                controller.last_attack = previous_attack
            if action['attack'] and applied and self.last_attack_sent:
                if self.hunting_style.enabled:
                    self.hunting_style.landing_attack_pending = False
                cast_progress.sent()
                if self.engaged is None or self.engaged['obj'] != obj:
                    self.engaged = dict(obj=obj, identity=m, attack_inputs=0)
                self.engaged['attack_inputs'] += 1
                self.report['engagement'] = dict(id=m['candidate_mob_id'], attack_inputs=self.engaged['attack_inputs'], evidence='attack inputs; HP percentage tracked separately')
                tactics = self.monster_tactics.status() if self.monster_tactics else None
                self.report.setdefault('attacks', []).append(dict(target_id=selected['candidate_mob_id'], distance=round(abs(m['a']['x'] - applied['x']), 2), x=applied['x'], y=applied['y'], target_x=m['a']['x'], target_y=m['a']['y'], vertical_offset=round(m['a']['y'] - applied['y'], 2), key=self.scheduler.last_key if self.scheduler else 'Control_L', monster=tactics, t=round(time.monotonic() - self.began, 4)))
                del self.report['attacks'][:-1000]
        return 'combat deadline; replan'
