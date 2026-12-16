# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
"""Continuous launch/drop zones derived from connected map surfaces."""
import math

def merge(intervals):
    result = []
    for (lo, hi) in sorted(intervals):
        if result and lo <= result[-1][1] + 0.01:
            result[-1] = (result[-1][0], max(hi, result[-1][1]))
        else:
            result.append((lo, hi))
    return result

def surfaces(region, y, margin, adaptive=False):
    pieces = [(min(f['x1'], f['x2']), max(f['x1'], f['x2'])) for f in region['floors'] if f['x1'] != f['x2'] and (y is None or (abs(f['y1'] - y) <= 3 and abs(f['y2'] - y) <= 3))]
    result = []
    for (lo, hi) in merge(pieces):
        inset = min(margin, (hi - lo) / 3) if adaptive else margin
        if hi - lo >= max(8 if adaptive else 0, 2 * inset):
            result.append((lo + inset, hi - inset))
    return result

def jump_reach(height, rise, distance):
    """Leave landing margin rather than launching at the theoretical reach limit."""
    return min(distance * 0.9 if abs(rise) <= 3 else distance, max(32, (height - max(0, rise)) * (1.4 if rise <= 40 else 2.4)))

def sloped_jump_windows(patrol, source, target, source_y, target_y, jump_height, jump_distance, scale):

    def y_at(f, x):
        return f['y1'] + (x - f['x1']) * (f['y2'] - f['y1']) / (f['x2'] - f['x1'])
    result = []
    destination = patrol.regions[target]
    for floor in patrol.regions[source]['floors']:
        (a, b) = sorted((floor['x1'], floor['x2']))
        a = max(a + 3, destination['left'] - jump_distance)
        b = min(b - 3, destination['right'] + jump_distance)
        if a > b:
            continue
        for x in sorted({a, b, *range(math.ceil(a), math.floor(b) + 1, 4)}):
            sy = y_at(floor, x)
            if abs(sy - source_y) > 24:
                continue
            valid = False
            for upper in destination['floors']:
                (c, d) = sorted((upper['x1'], upper['x2']))
                margin = min(12, (d - c) / 3)
                for tx in (max(c + margin, min(d - margin, x)), c + margin, d - margin):
                    ty = y_at(upper, tx)
                    rise = sy - ty
                    if abs(ty - target_y) <= 12 and 12 <= rise <= jump_height and (abs(tx - x) <= jump_reach(jump_height, rise, jump_distance) * scale):
                        valid = True
                        break
                if valid:
                    break
            if valid:
                result.append((max(a, x - 2), min(b, x + 2)))
    return merge(result)

def transition_windows(patrol, source, target, source_y, target_y, action, jump_height, jump_distance, reach_scale=1.0):
    if source is None or target is None:
        return []
    descending = action in ('drop', 'step_down')
    source_spans = surfaces(patrol.regions[source], None if descending else source_y, 3)
    target_spans = surfaces(patrol.regions[target], None if descending else target_y, 12, adaptive=descending)
    if action == 'jump' and (not source_spans or not target_spans):
        return sloped_jump_windows(patrol, source, target, source_y, target_y, jump_height, jump_distance, max(0.5, min(1, reach_scale)))
    if action == 'jump':
        rise = source_y - target_y
        if not (abs(rise) <= 3 or 12 <= rise <= jump_height):
            return []
        reach = jump_reach(jump_height, rise, jump_distance) * max(0.5, min(1, reach_scale))
    elif action in ('drop', 'step_down') and target_y - source_y >= 12:
        reach = 0
    else:
        return []
    result = []
    for (a, b) in source_spans:
        for (c, d) in target_spans:
            (lo, hi) = (max(a, c - reach), min(b, d + reach))
            if action == 'jump' and abs(source_y - target_y) <= 3:
                if b + 3 < c - 12:
                    lo = max(lo, b + 3 - 32)
                elif d + 12 < a - 3:
                    hi = min(hi, a - 3 + 32)
            if lo <= hi:
                result.append((lo, hi))
    result = merge(result)
    if action in ('drop', 'step_down'):
        for f in patrol.footholds:
            if f in patrol.regions[source]['floors'] or f in patrol.regions[target]['floors']:
                continue
            if source_y + 8 < min(f['y1'], f['y2']) and max(f['y1'], f['y2']) < target_y - 3:
                (left, right) = (min(f['x1'], f['x2']) - 3, max(f['x1'], f['x2']) + 3)
                cut = []
                for (lo, hi) in result:
                    if hi < left or lo > right:
                        cut.append((lo, hi))
                    else:
                        if lo < left:
                            cut.append((lo, left))
                        if hi > right:
                            cut.append((right, hi))
                result = cut
    return result

def closest_entry(x, windows):
    return min((min(max(x, lo), hi) for (lo, hi) in windows), key=lambda value: abs(value - x)) if windows else None
