# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
"""Small, pure guards for target pursuit and bounded movement recovery."""
import math
PURSUIT_HOLD_SECONDS = 1.2
ROUTE_WAIT_SECONDS = 2.5
JUMP_LAUNCH_SECONDS = 0.35

def switch_allowed(now, selected_at, player_x, current_x, candidate_x, current_score, candidate_score):
    """Hold a pursuit briefly; require a material gain before changing targets.

    Efficiency scores are rates (higher is better). Reversing direction requires
    both a nearer candidate and a larger rate gain to prevent oscillation.
    """
    values = (now, selected_at, player_x, current_x, candidate_x, current_score, candidate_score)
    if not all((math.isfinite(v) for v in values)):
        return False
    if now - selected_at < PURSUIT_HOLD_SECONDS:
        return False
    if candidate_score <= current_score or candidate_score <= 0:
        return False
    current_distance = abs(current_x - player_x)
    candidate_distance = abs(candidate_x - player_x)
    reversing = (current_x - player_x) * (candidate_x - player_x) < 0
    if reversing:
        return candidate_distance + 48 <= current_distance and candidate_score >= max(0, current_score) * 1.5
    return candidate_distance + 24 <= current_distance or candidate_score >= max(0, current_score) * 1.25

def route_wait_expired(waiting, identity, now, timeout=ROUTE_WAIT_SECONDS):
    """Remember each target independently; retire its timer on timeout."""
    if not math.isfinite(now) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('Route wait requires a finite time and positive timeout.')
    started = waiting.setdefault(identity, now)
    if not math.isfinite(started) or now < started:
        waiting[identity] = now
        return False
    if now - started < timeout:
        return False
    waiting.pop(identity, None)
    return True

def jump_never_launched(elapsed, airborne, grounded, source, actual, timeout=JUMP_LAUNCH_SECONDS):
    """Abort steering only after a jump stayed grounded on its verified source."""
    return math.isfinite(elapsed) and elapsed >= timeout and (not airborne) and bool(grounded) and (source is not None) and (actual == source)
