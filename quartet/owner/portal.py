# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
import time, math
from .engine import MotionFailed

class PortalApproachFailed(MotionFailed):
    pass

class UnreachableExit(MotionFailed):
    pass

class MapConfirmationFailed(MotionFailed):
    pass

def portal_in_range(position, portal, grounded):
    return bool(grounded and abs(position['x'] - portal['x']) <= 14 and (abs(position['y'] - portal['y']) <= 32))

class PartyActivity:

    def ground_point(self, x, y, exact_x=False):
        candidates = []
        from .hunt_motion import height
        for f in self.patrol.footholds:
            if exact_x and (not min(f['x1'], f['x2']) <= x <= max(f['x1'], f['x2'])):
                continue
            cx = min(max(x, min(f['x1'], f['x2'])), max(f['x1'], f['x2']))
            cy = height(f, cx)
            if cy is not None:
                candidates.append((math.hypot(cx - x, cy - y), (cx, cy)))
        if not candidates:
            raise MotionFailed('No mapped ground beneath the portal.')
        (error, point) = min(candidates)
        if error > 80:
            raise MotionFailed('Portal or shop is not attached to known ground.')
        return point

    def cross_portal(self, hop):
        for attempt in range(3):
            try:
                return self.enter_portal(hop)
            except MapConfirmationFailed:
                raise
            except UnreachableExit:
                raise
            except PortalApproachFailed:
                raise
            except MotionFailed as exc:
                self.inputs.release()
                if self.transitioned():
                    self.confirm_map(hop['target'])
                    return
                if attempt == 2:
                    raise
                self.status(f'Realigning portal ({attempt + 2}/3): {exc}')
                self.wait(0.25)
            except (OSError, RuntimeError, ValueError) as exc:
                self.inputs.release()
                if self.transitioned():
                    self.confirm_map(hop['target'])
                    return
                if isinstance(exc, ValueError) or attempt == 2:
                    raise
                self.status(f'Retrying portal after an unstable position read ({attempt + 2}/3): {exc}')
                self.wait(0.25)

    def enter_portal(self, hop):
        self.expected_arrival = hop.get('arrival')
        p = hop['portal']
        if PartyActivity.try_portal_here(self, hop):
            return
        point = self.ground_point(p['x'], p['y'], exact_x=True)
        try:
            position = self.position()
            if not portal_in_range(position, p, self.grounded(position)):
                self.move_to(point, portal=p)
            position = self.position()
            if not portal_in_range(position, p, self.grounded(position)):
                self.walk(point, tolerance=3)
        except UnreachableExit:
            raise
        except (ValueError, MotionFailed) as exc:
            if self.transitioned():
                self.confirm_map(hop['target'])
                return
            raise PortalApproachFailed('Could not reach portal: ' + str(exc)) from exc
        self.phase = 'portal'
        self.status('Entering ' + self.portal_world[hop['target']]['name'])
        until = time.monotonic() + 4
        next_release = time.monotonic() + 0.3
        while time.monotonic() < until:
            self.guard()
            if self.transitioned():
                self.confirm_map(hop['target'])
                return
            position = self.position()
            if portal_in_range(position, p, self.grounded(position)) and abs(position['x'] - p['x']) > 6:
                self.walk((p['x'], position['y']), tolerance=3)
                position = self.position()
            if not portal_in_range(position, p, self.grounded(position)) and (abs(position['x'] - point[0]) > 6 or abs(position['y'] - point[1]) > 20):
                self.inputs.release()
                try:
                    self.move_to(point, portal=p)
                    aligned = self.position()
                    if not portal_in_range(aligned, p, self.grounded(aligned)):
                        self.walk(point, tolerance=3)
                except MotionFailed as exc:
                    if self.transitioned():
                        self.confirm_map(hop['target'])
                        return
                    raise PortalApproachFailed('Could not realign with portal: ' + str(exc)) from exc
            keys = ['Up']
            self.inputs.apply(dict(keys=keys, attack=False, expires_at=time.monotonic() + 0.15))
            self.wait(0.05)
            if self.transitioned():
                self.confirm_map(hop['target'])
                return
            if time.monotonic() >= next_release:
                self.inputs.release()
                self.wait(0.12)
                next_release = time.monotonic() + 0.3
        self.inputs.release()
        raise MotionFailed('Portal did not load the expected next map.')

    def try_portal_here(self, hop):
        position = self.position()
        portal = hop['portal']
        if not portal_in_range(position, portal, self.grounded(position)):
            return False
        self.inputs.release()
        self.phase = 'portal'
        self.status('Trying portal entry from current position')
        until = time.monotonic() + 1.2
        release_at = time.monotonic() + 0.25
        try:
            while time.monotonic() < until:
                self.guard()
                if self.transitioned():
                    self.confirm_map(hop['target'])
                    return True
                position = self.position()
                if not portal_in_range(position, portal, self.grounded(position)):
                    break
                self.inputs.apply(dict(keys=['Up'], attack=False, expires_at=time.monotonic() + 0.15))
                self.wait(0.05)
                if self.transitioned():
                    self.confirm_map(hop['target'])
                    return True
                if time.monotonic() >= release_at:
                    self.inputs.release()
                    self.wait(0.1)
                    release_at = time.monotonic() + 0.25
        finally:
            self.inputs.release()
        return False
