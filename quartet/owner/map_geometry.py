# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
def flatten(node):
    if isinstance(node, dict):
        if all((k in node for k in ('x1', 'y1', 'x2', 'y2'))):
            yield node
        else:
            for value in node.values():
                yield from flatten(value)

def geometry_signature(map_data):
    import hashlib, json
    floors = [tuple((f[k] for k in ('x1', 'y1', 'x2', 'y2'))) for f in flatten(map_data['foothold'])]
    return hashlib.sha256(json.dumps([map_data['id'], floors], separators=(',', ':')).encode()).hexdigest()

def geometry_cache_path(map_id):
    from ..store import settings_dir
    return settings_dir() / 'navigation-cache' / f'{int(map_id)}.json'
