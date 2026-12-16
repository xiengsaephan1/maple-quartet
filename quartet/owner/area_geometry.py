# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
"""World-coordinate polygon boundaries and exact line clipping."""
import math

def boundary_points(value):
    if value is None:
        return None
    if not isinstance(value, dict) or value.get('kind') not in ('circle', 'polygon'):
        raise ValueError('Invalid drawn area.')
    points = value.get('points')
    if not isinstance(points, list) or not 3 <= len(points) <= 256:
        raise ValueError('Draw a closed area with at least three points.')
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 2 or any((type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 100000 for v in point)):
            raise ValueError('Invalid area coordinates.')
    if abs(sum((a[0] * b[1] - b[0] * a[1] for (a, b) in zip(points, points[1:] + points[:1])))) < 2:
        raise ValueError('Draw a larger area.')
    return points

def inside(points, x, y):
    if points is None:
        return True
    odd = False
    for (a, b) in zip(points, points[1:] + points[:1]):
        (dx, dy) = (b[0] - a[0], b[1] - a[1])
        if abs((x - a[0]) * dy - (y - a[1]) * dx) < 1e-06 and min(a[0], b[0]) - 1e-06 <= x <= max(a[0], b[0]) + 1e-06 and (min(a[1], b[1]) - 1e-06 <= y <= max(a[1], b[1]) + 1e-06):
            return True
        if (a[1] > y) != (b[1] > y) and x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]:
            odd = not odd
    return odd

def clip_segment(points, start, end):
    if points is None:
        return [(0.0, 1.0)]
    (dx, dy) = (end[0] - start[0], end[1] - start[1])
    cuts = {0.0, 1.0}
    for (a, b) in zip(points, points[1:] + points[:1]):
        (ex, ey) = (b[0] - a[0], b[1] - a[1])
        den = dx * ey - dy * ex
        if abs(den) < 1e-09:
            continue
        (ax, ay) = (a[0] - start[0], a[1] - start[1])
        t = (ax * ey - ay * ex) / den
        u = (ax * dy - ay * dx) / den
        if 0 <= t <= 1 and 0 <= u <= 1:
            cuts.add(t)
    cuts = sorted(cuts)
    return [(a, b) for (a, b) in zip(cuts, cuts[1:]) if b - a > 1e-08 and inside(points, start[0] + dx * (a + b) / 2, start[1] + dy * (a + b) / 2)]

def segment_inside(points, start, end):
    if not inside(points, *start) or not inside(points, *end):
        return False
    return sum((b - a for (a, b) in clip_segment(points, start, end))) >= 1 - 1e-07

def clip_floor(points, floor):
    result = []
    for (a, b) in clip_segment(points, (floor['x1'], floor['y1']), (floor['x2'], floor['y2'])):
        item = dict(floor)
        for axis in ('x', 'y'):
            delta = floor[axis + '2'] - floor[axis + '1']
            item[axis + '1'] = floor[axis + '1'] + a * delta
            item[axis + '2'] = floor[axis + '1'] + b * delta
        result.append(item)
    return result

def circle_boundary(x, y, radius):
    return dict(kind='circle', points=[[x + radius * math.cos(2 * math.pi * i / 64), y + radius * math.sin(2 * math.pi * i / 64)] for i in range(64)])
