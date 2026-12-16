# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
"""Validated live rope-column hints and bounded candidates for malformed spans."""
import json
import math
from .map_geometry import flatten, geometry_signature, geometry_cache_path
from .report_io import atomic_write
from .hunt_motion import height

def observation_path(map_id):
    return geometry_cache_path(map_id).with_name(f'{int(map_id)}-ropes.json')

def prepare_ropes(map_data, jump_height=78):
    result = dict(map_data, ladderRope={k: dict(r) for (k, r) in map_data.get('ladderRope', {}).items()})
    floors = [f for f in flatten(map_data['foothold']) if f['x1'] != f['x2']]
    for rope in result['ladderRope'].values():
        rope['_atlas_rope'] = [rope['x'], rope['y1'], rope['y2']]
        if rope['y1'] < rope['y2']:
            continue
        x = rope['x']
        hint = min(rope['y1'], rope['y2'])
        levels = sorted((v for f in floors if (v := height(f, x)) is not None))
        tops = [v for v in levels if abs(v - hint) <= 40]
        if not tops:
            continue
        top = min(tops, key=lambda y: abs(y - hint))
        below = [v for v in levels if jump_height < v - top <= 650]
        if not below:
            continue
        rope.update(y1=round(top) + 2, y2=round(min(below) - min(40, jump_height / 2)), span_unverified=True)
    try:
        cached = json.loads(observation_path(map_data['id']).read_text())
        if cached.get('signature') == geometry_signature(map_data):
            for (key, record) in cached.get('columns', {}).items():
                rope = result['ladderRope'].get(key)
                x = record.get('x')
                if rope and record.get('atlas_rope') == rope['_atlas_rope'] and (type(x) in (int, float)) and math.isfinite(x) and (abs(x - rope['x']) <= 120):
                    rope['x'] = x
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return result

def remember_column(map_data, rope, x):
    key = next((k for (k, r) in map_data.get('ladderRope', {}).items() if r is rope), None)
    if key is None:
        return
    original = rope.get('_atlas_rope', [rope['x'], rope['y1'], rope['y2']])
    if not math.isfinite(x) or abs(x - original[0]) > 120:
        return
    rope['x'] = x
    if 'id' not in map_data:
        return
    path = observation_path(map_data['id'])
    signature = geometry_signature(map_data)
    try:
        data = json.loads(path.read_text())
        if data.get('signature') != signature:
            data = {}
    except (OSError, ValueError):
        data = {}
    data.update(signature=signature)
    data.setdefault('columns', {})[key] = dict(x=x, atlas_rope=original)
    try:
        atomic_write(path, json.dumps(data, indent=2))
    except OSError:
        pass
