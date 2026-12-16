"""Single serialized input owner; emergency release bypasses the action queue."""
from dataclasses import dataclass
import threading
import time


class ObservationUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Observation:
    identity: str
    build: str
    epoch: int
    map_id: int
    channel: int
    x: float
    y: float
    loading: bool = False
    ld: bool = False


def coherent(read, release, attempts=3):
    """Reader must expose epoch changes across transitions and internal coherence."""
    for _ in range(attempts):
        try:
            a, b = read(), read()
            if a == b and not a.loading:
                return b
        except (OSError, ValueError, ObservationUnavailable):
            pass
        release()
    raise ObservationUnavailable("No coherent observation; keys released")


class Owner:
    def __init__(self, inputs, identity, build, alarm=lambda: None):
        self.inputs, self.identity, self.build, self.alarm = inputs, identity, build, alarm
        self.lock = threading.RLock()
        self.cancelled = threading.Event()
        self.ld_paused = False

    def stop(self):
        self.cancelled.set()
        # Inputs.release must be independently thread safe and idempotent.
        self.inputs.release()

    def guard(self, observation):
        if observation.ld:
            if not self.ld_paused:
                self.alarm()
            self.ld_paused = True
        if (self.cancelled.is_set() or self.ld_paused or observation.loading or
                observation.identity != self.identity or observation.build != self.build):
            self.inputs.release()
            raise ObservationUnavailable("Stopped, LD, transition, or identity/build mismatch")

    def manual_ld_clearance(self, read):
        with self.lock:
            observed = coherent(read, self.inputs.release)
            if observed.ld:
                raise ObservationUnavailable("LD remains active")
            self.ld_paused = False
            self.guard(observed)

    def act(self, read, choose, verify, timeout=3):
        with self.lock:
            try:
                initial = coherent(read, self.inputs.release)
                self.guard(initial)
                action = choose(initial)
                # Fresh guard immediately before normal keyboard/mouse action.
                current = coherent(read, self.inputs.release)
                self.guard(current)
                if (current.epoch,current.map_id,current.channel) != (initial.epoch,initial.map_id,initial.channel):
                    raise ObservationUnavailable("Transition occurred during alignment")
                action(self.inputs)
                deadline = time.monotonic()+timeout
                while time.monotonic() < deadline:
                    observed = coherent(read, self.inputs.release)
                    self.guard(observed)
                    if verify(initial, observed):
                        return observed
                    if self.cancelled.wait(.02):
                        break
                raise TimeoutError("Outcome not verified; no blind retry")
            finally:
                self.inputs.release()


class Watchdog:
    def __init__(self, seconds=10):
        self.seconds, self.last, self.progress = seconds, None, None

    def observe(self, progress, now=None):
        now = time.monotonic() if now is None else now
        if self.last is None or progress != self.progress:
            self.last, self.progress = now, progress
        if now-self.last >= self.seconds:
            raise TimeoutError("Objective progress stalled; choose a verified alternative or pause")
