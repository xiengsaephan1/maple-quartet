# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
"""Input sequence verified by bounded live rope probes."""

def grab_keys(elapsed, moving, side):
    keys = [side] if moving and elapsed < 1.1 else []
    if elapsed < 0.12:
        keys.append('space')
    if elapsed >= 0.05:
        keys.append('Up')
    return tuple(keys)
