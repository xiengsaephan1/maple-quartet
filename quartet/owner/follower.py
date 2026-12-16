# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
import time, json
from .engine import OwnerEngine, MotionFailed, RetargetNeeded, routes
from .input_scheduler import read_animation

class RoutePending(MotionFailed):
    pass

class OwnerFollower(OwnerEngine):

    def await_movement_idle(self, timeout=1.2):
        self.keys()
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            p = self.position()
            if not self.grounded(p):
                raise RoutePending('Waiting for ground before the next jump')
            try:
                animation = read_animation(self.reader, self.actor)
            except (OSError, RuntimeError, ValueError):
                animation = None
            if animation is not None and animation.action == -1:
                return p
            self.tick(())
        raise MotionFailed('Previous animation did not release movement; retrying the jump.')

    def approach_transition(self, launch, landing, action):
        if action == 'jump':
            self.await_movement_idle()
        return super().approach_transition(launch, landing, action)

    def arm_flowing_jump(self, landing):
        before = dict(self.last_p)
        if not self.grounded(before):
            raise RoutePending('Waiting for ground before takeoff')
        side = 'Right' if landing[0] > before['x'] else 'Left'
        self.keys((side, 'space') if abs(landing[0] - before['x']) > 3 else ('space',))
        self._flowing_jump_before = before

    def jump_to(self, point, before, next_point=None):
        armed = getattr(self, '_flowing_jump_before', None)
        self._flowing_jump_before = None
        if armed is not None:
            before = armed
        else:
            before = self.await_movement_idle()
        return super().jump_to(point, before, next_point)

    @staticmethod
    def grounded(p):
        return not p.get('navigation_wall', False) and p['foothold_fields_agree'] and (int(p.get('encoded_foothold', '0'), 16) >= 65536)

    def dismount_rope_top(self, rope, landing, next_point=None):
        from .hunt_motion import height
        region_id = self.patrol.region_at(rope['x'], rope['y1'], tolerance=16)
        if region_id is not None:
            region = self.patrol.regions[region_id]
            center = (region['left'] + region['right']) / 2
            ys = [y for f in region['floors'] if (y := height(f, center)) is not None]
            if ys:
                next_point = (center, min(ys, key=lambda y: abs(y - rope['y1'])))
        super().dismount_rope_top(rope, landing, next_point)
        self.keys()
        self.settle(timeout=2)
        return False

    def drop_to(self, point, before):
        return super().drop_to(point, before)

    def grab_rope(self, point, direction):
        p = self.position()
        rope = next((r for r in self.map['ladderRope'].values() if abs(r['x'] - p['x']) < 2 and abs(r['x'] - point[0]) < 3 and (r['y1'] - 8 <= p['y'] <= r['y2'] + 8)), None)
        if rope and (not self.grounded(p)):
            self.keys((direction,))
            return rope
        return super().grab_rope(point, direction)

    def finish_climb(self, landing, direction, next_point=None):
        rope = next((r for r in self.map['ladderRope'].values() if abs(r['x'] - landing[0]) < 3 and r['y1'] + 20 < landing[1] < r['y2'] - 20), None)
        if rope:
            self.keys()
            return False
        return super().finish_climb(landing, direction, next_point)

    def execute(self, point, action, *args, **kwargs):
        try:
            return super().execute(point, action, *args, **kwargs)
        except RoutePending:
            raise
        except MotionFailed as exc:
            key = (action, round(point[0]), round(point[1]))
            if not hasattr(self, '_failed_routes'):
                self._failed_routes = {}
            self._failed_routes[key] = time.monotonic() + 20
            if action == 'drop' and str(exc) == 'Drop did not leave the source platform.':
                p = self.last_p
                region = self.patrol.region_at(p['x'], p['y'], tolerance=12)
                if region is not None:
                    shape = min((tuple((f[k] for k in ('x1', 'y1', 'x2', 'y2'))) for f in self.patrol.regions[region]['floors']))
                    self._failed_routes[('drop_surface', *shape)] = time.monotonic() + 20
            print('FOLLOW_AVOID ' + json.dumps(dict(action=action, target=list(point), seconds=20)), flush=True)
            raise

    def route(self, p):
        self._flowing_jump_before = None
        goal = (self.target['x'], self.target['y'])
        start = (p['x'], p['y'])
        prefix = []
        if not self.grounded(p):
            rope = next((r for r in self.map['ladderRope'].values() if abs(r['x'] - p['x']) < 2 and r['y1'] - 8 <= p['y'] <= r['y2'] + 8), None)
            if rope:
                if abs(goal[0] - rope['x']) < 3 and rope['y1'] + 20 < goal[1] < rope['y2'] - 20:
                    return [(goal, 'climb')]
                top = (rope['x'], rope['y1'])
                prefix = [(top, 'climb')]
                start = top
            else:
                raise RoutePending('Waiting for a grounded position before planning')
        now = time.monotonic()
        self._failed_routes = {k: v for (k, v) in getattr(self, '_failed_routes', {}).items() if v > now}
        self.blocked = set(self._failed_routes)
        limits = dict(jump_height=78, jump_distance=120, continuous_slopes=True, jump_anchor_search=True, blocked_moves=set(self._failed_routes))
        try:
            return prefix + routes.plan(self.map, start, goal, limits)
        except ValueError as exc:
            rope = next((r for r in self.map['ladderRope'].values() if abs(r['x'] - goal[0]) < 3 and r['y1'] + 20 < goal[1] < r['y2'] - 20), None)
            if rope and start[1] <= rope['y1'] + 20:
                top = (rope['x'], rope['y1'])
                try:
                    return prefix + routes.plan(self.map, start, top, limits) + [(goal, 'climb')]
                except ValueError as fallback:
                    if str(fallback) in ('No connected WZ platform route from current position', 'Position is not on a known WZ platform'):
                        raise RoutePending(str(fallback)) from fallback
                    raise
            if str(exc) == 'No connected WZ platform route from current position':
                if self._failed_routes:
                    try:
                        retry = routes.plan(self.map, start, goal, dict(limits, blocked_moves=set()))
                        print('FOLLOW_RETRY_ONLY_ROUTE: no alternate route; retrying the verified connection.', flush=True)
                        return prefix + retry
                    except ValueError:
                        pass
                raise RoutePending('No route currently available; retrying as leader moves or failed moves cool down') from exc
            if str(exc) == 'Position is not on a known WZ platform':
                raise RoutePending('Leader is between mapped platforms; waiting for a route') from exc
            raise
