# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
"""Geometry for climbing hanging ropes and jumping sideways onto a platform."""
import json

def height_at(f, x):
    return f['y1'] + (x - f['x1']) * (f['y2'] - f['y1']) / (f['x2'] - f['x1'])

def rope_jump_edges(map_data, floors, height=78, distance=120):
    edges = []
    for (key, rope) in map_data.get('ladderRope', {}).items():
        x = rope['x']
        sources = []
        for (i, f) in enumerate(floors):
            (lo, hi) = sorted((f['x1'], f['x2']))
            if lo <= x <= hi:
                y = height_at(f, x)
                if -4 <= y - rope['y2'] <= height:
                    sources.append((y, i))
        if not sources:
            continue
        (source_y, source_index) = min(sources)
        from .hunt_motion import merge
        spans = merge([(min(f['x1'], f['x2']), max(f['x1'], f['x2'])) for f in floors if abs(f['y1'] - source_y) <= 3 and abs(f['y2'] - source_y) <= 3])
        if not any((lo + 8 <= x <= hi - 8 for (lo, hi) in spans)):
            continue
        for (i, f) in enumerate(floors):
            (lo, hi) = sorted((f['x1'], f['x2']))
            if hi - lo < 24:
                continue
            margin = min(12, (hi - lo) / 3)
            if x < lo:
                target_x = lo + margin
            elif x > hi:
                target_x = hi - margin
            else:
                choices = [tx for tx in (x - 32, x + 32) if lo + margin <= tx <= hi - margin]
                if not choices:
                    continue
                target_x = min(choices, key=lambda tx: abs(tx - x))
            dx = abs(target_x - x)
            target_y = height_at(f, target_x)
            if dx < 18 or dx > distance or source_y - target_y < 40:
                continue
            exit_y = max(rope['y1'] + 4, min(rope['y2'] - 4, target_y - max(24, dx * 0.8 + 24)))
            rise = max(0, exit_y - target_y)
            if rise > height or dx > min(distance, max(32, (height - rise) * 2.4)):
                continue
            if source_y - exit_y < 20:
                continue
            action = f"rope_jump:{x}:{rope['y1']}:{rope['y2']}:{exit_y}"
            edges.append(dict(rope=key, source=(x, source_y), landing=(target_x, target_y), source_index=source_index, target_index=i, action=action, exit_y=exit_y))
    return edges

def transfer_heights(source, target, height=78, distance=120, current_y=None):
    dx = abs(target['x'] - source['x'])
    if not 18 <= dx <= distance * 0.9:
        return None
    fall_budget = max(60, dx * 1.25)
    low = max(source['y1'] + 12, target['y1'] + 12 - fall_budget)
    high = min(source['y2'] - 12, target['y2'] - 24 - fall_budget)
    if low > high:
        return None
    launch = high if current_y is None else max(low, min(high, current_y))
    return (launch, launch + fall_budget)

def rope_transfer_edges(map_data, floors, height=78, distance=120):
    """Ground-to-ground routes through two ropes, with a derived launch height."""
    floors = list(floors)
    edges = []
    ropes = map_data.get('ladderRope', {})
    for (source_key, source) in ropes.items():
        starts = []
        for (i, floor) in enumerate(floors):
            (lo, hi) = sorted((floor['x1'], floor['x2']))
            if lo + 8 <= source['x'] <= hi - 8:
                y = height_at(floor, source['x'])
                if -4 <= y - source['y2'] <= height:
                    starts.append((y, i))
        if not starts:
            continue
        (source_y, source_index) = min(starts)
        for (target_key, target) in ropes.items():
            heights = transfer_heights(source, target, height, distance)
            if source_key == target_key or heights is None:
                continue
            (launch_y, catch_y) = heights
            virtual = dict(x1=target['x'] - 20, x2=target['x'] + 20, y1=target['y2'] + min(40, height), y2=target['y2'] + min(40, height))
            for landing in rope_jump_edges(dict(ladderRope={target_key: target}), floors + [virtual], height, distance):
                if landing['target_index'] >= len(floors) or landing['target_index'] == source_index:
                    continue
                if source_y - landing['landing'][1] < 40:
                    continue
                spec = dict(source=[source[k] for k in ('x', 'y1', 'y2')], target=[target[k] for k in ('x', 'y1', 'y2')], launch_y=launch_y, catch_y=catch_y, exit_y=landing['exit_y'])
                action = 'rope_transfer:' + json.dumps(spec, separators=(',', ':'))
                edges.append(dict(source_rope=source_key, target_rope=target_key, rope=source_key, source=(source['x'], source_y), landing=landing['landing'], source_index=source_index, target_index=landing['target_index'], action=action, spec=spec))
    return edges

def side_rope_entries(rope, floors, height=78, distance=120, margin=12):
    """Ground launch anchors beside a rope, with conservative jump reach."""
    from .hunt_windows import jump_reach
    result = []
    x = rope['x']
    for (i, f) in enumerate(floors):
        (lo, hi) = sorted((f['x1'], f['x2']))
        if hi - lo < 2 * margin or lo <= x <= hi:
            continue
        launch_x = lo + margin if x < lo else hi - margin
        y = height_at(f, launch_x)
        rise = max(0, y - (rope['y2'] - 8))
        if y - rope['y1'] < 20 or rise > height:
            continue
        if abs(x - launch_x) > jump_reach(height, rise, distance):
            continue
        result.append(dict(source=(launch_x, y), source_index=i))
    return result

def direct_rope_approaches(path, start, ropes, height=78, distance=120):
    """Do not require landing on a staging ledge when the rope is reachable."""
    from .hunt_windows import jump_reach
    result = []
    previous = start
    i = 0
    while i < len(path):
        (point, action) = path[i]
        if action == 'jump':
            j = i + 1
            while j < len(path) and path[j][1] == 'walk':
                j += 1
            if j < len(path) and path[j][1] == 'jump_climb':
                goal = path[j][0]
                rope = next((r for r in ropes if abs(r['x'] - goal[0]) < 3 and abs(r['y1'] - goal[1]) < 8), None)
                if rope:
                    rise = max(0, previous[1] - (rope['y2'] + 3))
                    if rise <= height and abs(previous[0] - rope['x']) <= jump_reach(height, rise, distance):
                        result.append((goal, 'jump_climb'))
                        previous = goal
                        i = j + 1
                        continue
        result.append((point, action))
        previous = point
        i += 1
    return result
