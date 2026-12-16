# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
"""Geometry guards for short drop offsets, rope exits, and optional walking jumps."""
from .hunt_windows import merge

def height(f, x):
    (lo, hi) = sorted((f['x1'], f['x2']))
    if f['x1'] == f['x2'] or not lo <= x <= hi:
        return None
    return f['y1'] + (x - f['x1']) * (f['y2'] - f['y1']) / (f['x2'] - f['x1'])

def jump_landing_band(region, point):
    spans = []
    for floor in region['floors']:
        dy = floor['y2'] - floor['y1']
        if dy == 0:
            if abs(floor['y1'] - point[1]) > 12:
                continue
            (a, b) = sorted((floor['x1'], floor['x2']))
        else:
            (ta, tb) = sorted(((point[1] - 12 - floor['y1']) / dy, (point[1] + 12 - floor['y1']) / dy))
            (ta, tb) = (max(0, ta), min(1, tb))
            if ta > tb:
                continue
            (a, b) = sorted((floor['x1'] + ta * (floor['x2'] - floor['x1']), floor['x1'] + tb * (floor['x2'] - floor['x1'])))
        spans.append((a, b))
    spans = merge(spans)
    if not spans:
        return None
    (lo, hi) = min(spans, key=lambda span: abs(point[0] - min(max(point[0], span[0]), span[1])))
    margin = min(12, (hi - lo) / 4)
    return (lo + margin, hi - margin)

def jump_steering(x, velocity, band):
    projected = x + velocity * 0.12
    (lo, hi) = band
    if x < lo or projected < lo:
        return 'Right'
    if x > hi or projected > hi:
        return 'Left'
    return None

def first_below(floors, x, y):
    found = [v for f in floors if (v := height(f, x)) is not None and v > y + 8]
    return min(found) if found else None

def walkoff_transition(source, target, floors):
    """Short descent across real platform ends, including sloped surfaces."""
    if min(source['right'] - source['left'], target['right'] - target['left']) < 24:
        return None
    if 0 <= target['left'] - source['right'] <= 48:
        edge = source['right']
        sx = edge - 12
        tx = target['left'] + 20
    elif 0 <= source['left'] - target['right'] <= 48:
        edge = source['left']
        sx = edge + 12
        tx = target['right'] - 20
    else:
        return None

    def surface(region, x):
        ys = [v for f in region['floors'] if (v := height(f, x)) is not None]
        return min(ys) if ys else None
    (sy, ey, ty) = (surface(source, sx), surface(source, edge), surface(target, tx))
    if None in (sy, ey, ty) or not 12 <= ty - ey <= 160:
        return None
    below = first_below(floors, tx, ey)
    if below is None or abs(below - ty) > 3:
        return None
    return ((sx, sy), (tx, ty))

def drop_column(floors, ropes, current, landing, prefer_x=None):
    (x, y) = (current['x'], current['y'])
    spans = merge([(min(f['x1'], f['x2']), max(f['x1'], f['x2'])) for f in floors if abs(f['y1'] - y) <= 3 and abs(f['y2'] - y) <= 3 and (f['x1'] != f['x2'])])
    columns = [r['x'] for r in ropes if r['y1'] - 12 <= y <= r['y2'] + 12]
    candidates = []
    for offset in (0, -28, 28, -45, 45):
        cx = x + offset
        if any((abs(cx - rx) < 18 for rx in columns)):
            continue
        if not any((lo - 3 <= x <= hi + 3 and lo + 8 <= cx <= hi - 8 for (lo, hi) in spans)):
            continue
        floor = first_below(floors, cx, y)
        if floor is None or abs(floor - landing[1]) > 12:
            continue
        candidates.append((abs(offset), abs(cx - (prefer_x if prefer_x is not None else landing[0])), cx, floor))
    return min(candidates)[2:] if candidates else None

def rope_exit(floors, current, landing, prefer_x=None):
    choices = []
    for dx in (-32, 32):
        x = current['x'] + dx
        floor = first_below(floors, x, current['y'])
        if floor is not None and abs(floor - landing[1]) <= 12:
            choices.append((abs(x - (prefer_x if prefer_x is not None else landing[0])), x, floor))
    return min(choices)[1:] if choices else None

def walking_jump_clear(floors, ropes, portals, p, side, jump_height):
    (x, y) = (p['x'], p['y'])
    end = x + (140 if side == 'Right' else -140)
    (lo, hi) = sorted((x, end))
    spans = merge([(min(f['x1'], f['x2']), max(f['x1'], f['x2'])) for f in floors if abs(f['y1'] - y) <= 3 and abs(f['y2'] - y) <= 3 and (f['x1'] != f['x2'])])
    if not any((a + 24 <= lo and hi <= b - 24 for (a, b) in spans)):
        return False
    for f in floors:
        (a, b) = (max(lo, min(f['x1'], f['x2'])), min(hi, max(f['x1'], f['x2'])))
        if a > b:
            continue
        heights = [v for v in (height(f, a), height(f, b)) if v is not None]
        if heights and min(heights) < y - 8 and (max(heights) >= y - jump_height - 20):
            return False
    if any((lo - 20 <= r['x'] <= hi + 20 and r['y1'] <= y + 20 and (r['y2'] >= y - jump_height) for r in ropes)):
        return False
    if any((lo - 20 <= r['x'] <= hi + 20 and abs(r['y'] - y) < 80 for r in portals)):
        return False
    return True

def rope_for_move(ropes, point, current, direction, floors=(), jump_height=78):
    floors = list(floors)

    def connects(rope):
        if rope['y1'] - 8 <= point[1] <= rope['y2'] + 8:
            return True
        if direction != 'Down' or not 8 < point[1] - rope['y2'] <= jump_height:
            return False
        below = first_below(floors, rope['x'], rope['y2'])
        return below is not None and abs(below - point[1]) <= 4
    candidates = [r for r in ropes if abs(r['x'] - point[0]) <= 3 and connects(r)]
    if not candidates:
        return None

    def rank(rope):
        distance = max(rope['y1'] - current['y'], current['y'] - rope['y2'], 0)
        end = rope['y1'] if direction == 'Up' else rope['y2']
        return (distance, abs(end - point[1]))
    return min(candidates, key=rank)
