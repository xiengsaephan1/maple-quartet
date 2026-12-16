# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
from .hunt_windows import jump_reach
'Platform routes reconstructed from installed Classic World WZ geometry.'
import heapq, math

def local_portals(m):
    """Directed, non-scripted shortcuts with explicit same-map destinations."""
    named = {p['pn']: p for p in m.get('portal', {}).values() if p.get('pn') != 'sp'}
    return [(p, named[p['tn']]) for p in named.values() if p.get('pt') in (1, 2) and p.get('tm') == m['id'] and (p.get('tn') in named)]

def footholds(tree):
    for v in tree.values():
        if not isinstance(v, dict):
            continue
        if all((k in v for k in ('x1', 'x2', 'y1', 'y2'))):
            if v['x1'] != v['x2']:
                yield v
        else:
            yield from footholds(v)

def plan(m, start, goal, limits=None):
    limits = limits or {}
    height = limits.get('jump_height', 60)
    distance = limits.get('jump_distance', 60)
    floors = list(footholds(m['foothold']))
    if not floors:
        raise ValueError('No WZ walking surfaces')
    rope = next((l for l in m['ladderRope'].values() if abs(l['x'] - goal[0]) <= 18 and l['y1'] + 40 < goal[1] < l['y2'] - 20), None)
    if rope:
        route = plan(m, start, (rope['x'], rope['y1']), limits)
        previous = start
        for (i, (point, action)) in enumerate(route):
            if action in ('climb', 'jump_climb') and abs(point[0] - rope['x']) <= 18 and (point[1] <= goal[1] <= previous[1]):
                return route[:i] + [((rope['x'], goal[1]), action)]
            previous = point
        raise ValueError('No climbing approach to rope entrance')
    floor_cache = {}

    def floor(p):
        key = tuple(p)
        if key in floor_cache:
            return floor_cache[key]
        candidates = []
        for (i, f) in enumerate(floors):
            x = min(max(p[0], min(f['x1'], f['x2'])), max(f['x1'], f['x2']))
            y = f['y1'] + (x - f['x1']) * (f['y2'] - f['y1']) / (f['x2'] - f['x1'])
            candidates.append((math.hypot(x - p[0], y - p[1]), i))
        (error, i) = min(candidates)
        if error > 40:
            raise ValueError('Position is not on a known WZ platform')
        floor_cache[key] = i
        return i
    parents = list(range(len(floors)))

    def find(i):
        while parents[i] != i:
            i = parents[i]
        return i
    for (i, a) in enumerate(floors):
        for (j, b) in enumerate(floors[:i]):
            if any((math.dist(x, y) <= 3 for x in ((a['x1'], a['y1']), (a['x2'], a['y2'])) for y in ((b['x1'], b['y1']), (b['x2'], b['y2'])))):
                parents[find(i)] = find(j)
    points = [tuple(start), tuple(goal)]
    edges = []

    def edge(ends, action, both=False):
        a = len(points)
        points.extend(ends)
        edges.append((a, a + 1, action))
        if both:
            edges.append((a + 1, a, action))
    for l in m['ladderRope'].values():
        top = (l['x'], l['y1'])
        bottom = (l['x'], l['y2'])
        try:
            floor(top)
        except ValueError:
            continue
        from .rope_routes import side_rope_entries
        for candidate in side_rope_entries(l, floors, height, distance):
            if find(candidate['source_index']) != find(floor(top)):
                edge([candidate['source'], top], 'jump_climb')
        try:
            f = floors[floor(bottom)]
            if not min(f['x1'], f['x2']) <= l['x'] <= max(f['x1'], f['x2']):
                raise ValueError('Rope has no ground at its column.')
            y = f['y1'] + (l['x'] - f['x1']) * (f['y2'] - f['y1']) / (f['x2'] - f['x1'])
        except ValueError:
            below = [f['y1'] + (l['x'] - f['x1']) * (f['y2'] - f['y1']) / (f['x2'] - f['x1']) for f in floors if min(f['x1'], f['x2']) <= l['x'] <= max(f['x1'], f['x2']) and (limits.get('continuous_slopes') or abs(f['y1'] - f['y2']) <= 3)]
            below = [y for y in below if 0 < y - l['y2'] <= height]
            if not below:
                continue
            y = min(below)
        if y - l['y2'] > 20:
            edge([(l['x'], y), top], 'jump_climb')
            if limits.get('continuous_slopes'):
                edge([top, (l['x'], y)], 'climb')
        else:
            edge([top, (l['x'], y)], 'climb', True)
    from .rope_routes import rope_jump_edges, rope_transfer_edges
    rope_jumps = {}
    for candidate in rope_jump_edges(m, floors, height, distance):
        key = (candidate['rope'], find(candidate['source_index']), find(candidate['target_index']))
        old = rope_jumps.get(key)
        cost = abs(candidate['source'][1] - candidate['exit_y']) / 100 + abs(candidate['source'][0] - candidate['landing'][0]) / 180
        if old is None or cost < old[0]:
            rope_jumps[key] = (cost, candidate)
    for (_, candidate) in rope_jumps.values():
        edge([candidate['source'], candidate['landing']], candidate['action'])
    transfers = {}
    for candidate in rope_transfer_edges(m, floors, height, distance):
        spec = candidate['spec']
        key = (candidate['source_rope'], candidate['target_rope'], find(candidate['source_index']), find(candidate['target_index']))
        cost = (abs(candidate['source'][1] - spec['launch_y']) + abs(spec['catch_y'] - spec['exit_y'])) / 100 + 1.8
        if key not in transfers or cost < transfers[key][0]:
            transfers[key] = (cost, candidate)
    for (_, candidate) in transfers.values():
        edge([candidate['source'], candidate['landing']], candidate['action'])
    for (p, q) in local_portals(m):
        ends = [(p['x'], p['y']), (q['x'], q['y'])]
        try:
            for end in ends:
                floor(end)
        except ValueError:
            continue
        edge(ends, 'portal')
    jumps = {}
    drops = {}
    for (i, lower) in enumerate(floors):
        if abs(lower['y1'] - lower['y2']) > 3:
            continue
        (llo, lhi) = sorted((lower['x1'], lower['x2']))
        for (j, upper) in enumerate(floors):
            if find(i) == find(j) or abs(upper['y1'] - upper['y2']) > 3:
                continue
            (ulo, uhi) = sorted((upper['x1'], upper['x2']))
            rise = lower['y1'] - upper['y1']
            if abs(rise) <= 3 and min(uhi - ulo, lhi - llo) >= 24:
                ends = None
                if 0 < ulo - lhi <= distance:
                    ends = [(lhi - 12, lower['y1']), (ulo + 12, upper['y1'])]
                elif 0 < llo - uhi <= distance:
                    ends = [(llo + 12, lower['y1']), (uhi - 12, upper['y1'])]
                if ends and abs(ends[0][0] - ends[1][0]) <= distance:
                    key = (find(i), find(j))
                    cost = math.dist(start, ends[0]) + math.dist(*ends)
                    if key not in jumps or cost < jumps[key][0]:
                        jumps[key] = (cost, ends)
            if 12 <= rise <= height and uhi - ulo >= 24:
                inset = 8 if limits.get('jump_anchor_search') else 12
                margin = min(inset if limits.get('jump_anchor_search') else 20, (uhi - ulo) / 3)
                launch = min(inset, (lhi - llo) / 3)
                anchors = [start[0]]
                if limits.get('jump_anchor_search'):
                    anchors.extend((ulo + margin, uhi - margin, llo + launch, lhi - launch))
                for anchor in anchors:
                    x = min(max(anchor, ulo + margin), uhi - margin)
                    sx = min(max(x, llo + launch), lhi - launch)
                    if abs(sx - x) <= jump_reach(height, rise, distance):
                        ends = [(sx, lower['y1']), (x, upper['y1'])]
                        if ('jump', round(x), round(upper['y1'])) in limits.get('blocked_moves', set()):
                            continue
                        key = (find(i), find(j))
                        cost = math.dist(start, ends[0]) + (math.dist(*ends) if limits.get('jump_anchor_search') else 0)
                        if key not in jumps or cost < jumps[key][0]:
                            jumps[key] = (cost, ends)
            if 12 <= rise <= 650:
                (overlap_left, overlap_right) = (max(ulo, llo), min(uhi, lhi))
                inset = min(12, max(0, overlap_right - overlap_left) / 3)
                (left, right) = (overlap_left + inset, overlap_right - inset)
                if overlap_right - overlap_left >= 8 and left <= right:
                    x = min(max(start[0], left), right)
                    if not any((min(f['x1'], f['x2']) <= x <= max(f['x1'], f['x2']) and upper['y1'] + 4 < f['y1'] < lower['y1'] - 4 for f in floors)):
                        ends = [(x, upper['y1']), (x, lower['y1'])]
                        key = (find(j), find(i))
                        cost = math.dist(start, ends[0])
                        if key not in drops or cost < drops[key][0]:
                            drops[key] = (cost, ends)
                if rise <= 160 and min(uhi - ulo, lhi - llo) >= 24:
                    ends = None
                    if 0 <= llo - uhi <= 48:
                        ends = [(uhi - 12, upper['y1']), (llo + 20, lower['y1'])]
                    elif 0 <= ulo - lhi <= 48:
                        ends = [(ulo + 12, upper['y1']), (lhi - 20, lower['y1'])]
                    if ends and limits.get('jump_anchor_search'):
                        x = ends[1][0]
                        if any((find(k) == find(j) and min(f['x1'], f['x2']) <= x <= max(f['x1'], f['x2']) and (abs(f['y1'] + (x - f['x1']) * (f['y2'] - f['y1']) / (f['x2'] - f['x1']) - upper['y1']) <= 3) for (k, f) in enumerate(floors))):
                            ends = None
                    if ends and (not limits.get('continuous_slopes')):
                        edge(ends, 'step_down')
    if limits.get('continuous_slopes'):

        def surface_y(f, x):
            return f['y1'] + (x - f['x1']) * (f['y2'] - f['y1']) / (f['x2'] - f['x1'])
        for (i, lower) in enumerate(floors):
            (llo, lhi) = sorted((lower['x1'], lower['x2']))
            launch = min(8 if limits.get('jump_anchor_search') else 12, (lhi - llo) / 3)
            for (j, upper) in enumerate(floors):
                if find(i) == find(j) or (abs(lower['y1'] - lower['y2']) <= 3 and abs(upper['y1'] - upper['y2']) <= 3):
                    continue
                (ulo, uhi) = sorted((upper['x1'], upper['x2']))
                if uhi - ulo < 24:
                    continue
                margin = min(8 if limits.get('jump_anchor_search') else 12, (uhi - ulo) / 3)
                (overlap_left, overlap_right) = (max(ulo, llo), min(uhi, lhi))
                inset = min(12, max(0, overlap_right - overlap_left) / 3)
                (left, right) = (overlap_left + inset, overlap_right - inset)
                if overlap_right - overlap_left >= 8 and left <= right:
                    for x in (min(max(start[0], left), right), left, right):
                        (top, bottom) = (surface_y(upper, x), surface_y(lower, x))
                        if 12 <= bottom - top <= 650 and (not any((min(f['x1'], f['x2']) <= x <= max(f['x1'], f['x2']) and top + 4 < surface_y(f, x) < bottom - 3 for f in floors))):
                            key = (find(j), find(i))
                            ends = [(x, top), (x, bottom)]
                            cost = math.dist(start, ends[0])
                            if key not in drops or cost < drops[key][0]:
                                drops[key] = (cost, ends)
                for anchor in (start[0], ulo + margin, uhi - margin, llo + launch, lhi - launch):
                    x = min(max(anchor, ulo + margin), uhi - margin)
                    sx = min(max(x, llo + launch), lhi - launch)
                    rise = surface_y(lower, sx) - surface_y(upper, x)
                    if 12 <= rise <= height and abs(sx - x) <= jump_reach(height, rise, distance):
                        ends = [(sx, surface_y(lower, sx)), (x, surface_y(upper, x))]
                        if ('jump', round(x), round(ends[1][1])) in limits.get('blocked_moves', set()):
                            continue
                        key = (find(i), find(j))
                        cost = math.dist(start, ends[0]) + math.dist(*ends)
                        if key not in jumps or cost < jumps[key][0]:
                            jumps[key] = (cost, ends)
        from .hunt_motion import walkoff_transition
        regions = {}
        for (i, f) in enumerate(floors):
            regions.setdefault(find(i), []).append(f)
        regions = [dict(floors=pieces, left=min((min(f['x1'], f['x2']) for f in pieces)), right=max((max(f['x1'], f['x2']) for f in pieces))) for pieces in regions.values()]
        for source in regions:
            for target in regions:
                if source is target:
                    continue
                ends = walkoff_transition(source, target, floors)
                if ends is not None:
                    edge(ends, 'step_down')
    for (_, ends) in jumps.values():
        edge(ends, 'jump')
    for (_, ends) in drops.values():
        edge(ends, 'drop')
    for f in floors:
        points.extend([(f['x1'], f['y1']), (f['x2'], f['y2'])])
    groups = [find(floor(p)) for p in points]
    supports = []
    if limits.get('continuous_slopes'):
        for (x, y) in points:
            supports.append({k for (k, f) in enumerate(floors) if min(f['x1'], f['x2']) <= x <= max(f['x1'], f['x2']) and abs(f['y1'] + (x - f['x1']) * (f['y2'] - f['y1']) / (f['x2'] - f['x1']) - y) <= 3})
    by_group = {}
    for (i, group) in enumerate(groups):
        by_group.setdefault(group, []).append(i)
    for (i, a) in enumerate(points):
        for j in by_group[groups[i]]:
            b = points[j]
            if i != j and (abs(a[1] - b[1]) <= 40 or (supports and (not supports[i].isdisjoint(supports[j])))):
                edges.append((i, j, 'walk'))
    graph = {i: [] for i in range(len(points))}
    for (a, b, action) in edges:
        if (action, round(points[b][0]), round(points[b][1])) in limits.get('blocked_moves', set()):
            continue
        if action == 'drop':
            shape = min((tuple((f[k] for k in ('x1', 'y1', 'x2', 'y2'))) for (i, f) in enumerate(floors) if find(i) == groups[a]))
            if ('drop_surface', *shape) in limits.get('blocked_moves', set()):
                continue
        cost = 0.6 if action == 'portal' else 0.9 if action in ('jump', 'jump_climb') else 0.35 + math.dist(points[a], points[b]) / 450 if action == 'drop' else math.dist(points[a], points[b]) / (100 if action == 'climb' else 180)
        if action.startswith('rope_jump:'):
            exit_y = float(action.split(':')[4])
            cost = 0.9 + abs(points[a][1] - exit_y) / 100 + abs(points[b][0] - points[a][0]) / 180
        if action.startswith('rope_transfer:'):
            import json
            spec = json.loads(action.split(':', 1)[1])
            cost = 1.8 + (abs(points[a][1] - spec['launch_y']) + abs(spec['catch_y'] - spec['exit_y'])) / 100
        if action == 'climb' and points[b][1] > points[a][1]:
            cost += 0.45
        cost += limits.get('move_penalties', {}).get(f'{action}:{round(points[b][0])}:{round(points[b][1])}', 0)
        graph[a].append((b, action, cost))
    queue = [(0, 0, [])]
    best = {0: 0}
    while queue:
        (cost, node, path) = heapq.heappop(queue)
        if node == 1:
            return [(points[i], action) for (i, action) in path]
        if cost != best[node]:
            continue
        for (nxt, action, weight) in graph[node]:
            total = cost + weight
            if total < best.get(nxt, float('inf')):
                best[nxt] = total
                heapq.heappush(queue, (total, nxt, path + [(nxt, action)]))
    raise ValueError('No connected WZ platform route from current position')
