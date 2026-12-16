# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
"""Walkable map regions, coverage tracking, and deterministic patrol selection."""
import math

def platform_regions(footholds, min_width=24):
    floors = [f for f in footholds if f['x1'] != f['x2']]
    parents = list(range(len(floors)))

    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i
    for (i, a) in enumerate(floors):
        for (j, b) in enumerate(floors[:i]):
            if any((math.dist(p, q) <= 3 for p in ((a['x1'], a['y1']), (a['x2'], a['y2'])) for q in ((b['x1'], b['y1']), (b['x2'], b['y2'])))):
                parents[root(i)] = root(j)
    groups = {}
    for (i, floor) in enumerate(floors):
        groups.setdefault(root(i), []).append(floor)
    result = []
    for pieces in groups.values():
        left = min((min(f['x1'], f['x2']) for f in pieces))
        right = max((max(f['x1'], f['x2']) for f in pieces))
        safe = [f for f in pieces if abs(f['y1'] - f['y2']) <= 3 and abs(f['x2'] - f['x1']) >= 24]
        if not safe:
            if right - left < min_width:
                continue
            safe = pieces
        center = (left + right) / 2
        floor = min(safe, key=lambda f: abs((f['x1'] + f['x2']) / 2 - center))
        anchor = ((floor['x1'] + floor['x2']) / 2, (floor['y1'] + floor['y2']) / 2)
        result.append(dict(id=len(result), anchor=anchor, floors=pieces, left=left, right=right))
    return result

class Patrol:

    def __init__(self, footholds, min_width=24):
        self.footholds = list(footholds)
        self.regions = platform_regions(self.footholds, min_width=min_width)
        self.visited = {}
        self.cooldowns = {}

    def region_at(self, x, y, tolerance=12):
        matches = []
        for region in self.regions:
            for f in region['floors']:
                (lo, hi) = sorted((f['x1'], f['x2']))
                if lo <= x <= hi:
                    ground_y = f['y1'] + (x - f['x1']) * (f['y2'] - f['y1']) / (f['x2'] - f['x1'])
                    if abs(ground_y - y) <= tolerance:
                        matches.append((abs(ground_y - y), region['id']))
        return min(matches)[1] if matches else None

    def observe(self, x, y, now):
        region = self.region_at(x, y, tolerance=4)
        if region is not None:
            self.visited[region] = now
        return region

    def candidates(self, now):
        return sorted((r for r in self.regions if self.cooldowns.get(r['id'], 0) <= now), key=lambda r: (r['id'] in self.visited, self.visited.get(r['id'], 0), r['id']))

    def coverage(self):
        return dict(total_regions=len(self.regions), visited_regions=len(self.visited), visited_ids=sorted(self.visited), unvisited_ids=[r['id'] for r in self.regions if r['id'] not in self.visited])
