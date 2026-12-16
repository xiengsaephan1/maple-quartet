# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
def match_shapes(shapes, records):
    matches = []
    for record in records:
        static = {tuple(f) for f in record['shapes']}
        overlap = len(shapes & static)
        if overlap:
            matches.append(dict(id=record['id'], name=record['name'], overlap=overlap, fraction=overlap / max(1, len(shapes)), footholds=len(static), ropes=record['ropes']))
    return sorted(matches, key=lambda m: m['overlap'], reverse=True)[:10]
