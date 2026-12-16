"""Authenticated protocol and conservative four-member repot barrier.

Transport-neutral: HTTPS is preferred over input-consuming Party chat. State
messages are snapshots; lost messages are repaired by retry with the same sequence.
"""
from dataclasses import dataclass
import hashlib
import hmac
import json
import time
import uuid

STATES = {"training", "idle", "low supplies", "traveling", "shopping", "returning", "ready", "failed", "disconnected"}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sign(body, key):
    return {"body": body, "mac": hmac.new(key, canonical(body), hashlib.sha256).hexdigest()}


class Protocol:
    def __init__(self, store, session, identities, keys, ttl=30):
        if len(identities) != 4 or set(identities) != set(keys) or len(set(identities.values())) != 4:
            raise ValueError("Exactly four unique configured identities and member keys required")
        if any(len(k) < 32 for k in keys.values()):
            raise ValueError("Use independent keys of at least 32 bytes")
        self.store, self.session, self.identities, self.keys, self.ttl = store, session, identities, keys, ttl

    def receive(self, packet, now=None):
        now = time.time() if now is None else now
        body, mac = packet["body"], packet["mac"]
        sender = body["sender"]
        if sender not in self.keys or not hmac.compare_digest(mac, sign(body, self.keys[sender])["mac"]):
            raise ValueError("Untrusted member or invalid MAC")
        if body["session"] != self.session or body["identity"] != self.identities[sender]:
            raise ValueError("Wrong session or character identity")
        if type(body["sent"]) not in (int,float) or not 0 <= now-body["sent"] <= self.ttl:
            raise ValueError("Expired or future message")
        if type(body["seq"]) is not int or not 1 <= body["seq"] < 2**53:
            raise ValueError("Invalid sequence")
        if body["state"] not in STATES:
            raise ValueError("Invalid state")
        fresh = self.store.accept_message(self.session,sender,body["seq"],hashlib.sha256(canonical(body)).hexdigest())
        return {"ack": body["seq"], "fresh": fresh, "sender": sender, "body": body}


@dataclass
class Member:
    identity: str
    state: str = "disconnected"
    map_id: int | None = None
    channel: int | None = None
    seen: float = 0
    was_training: bool = False
    training_intent: bool = False
    trip: str | None = None


class Team:
    def __init__(self, identities, coordinator, map_id, channel, timeout=30):
        if len(identities) != 4 or coordinator not in identities or len(set(identities.values())) != 4:
            raise ValueError("Four distinct members and a coordinator required")
        self.members = {k: Member(v) for k,v in identities.items()}
        self.coordinator, self.home, self.timeout = coordinator, (map_id,channel), timeout
        self.trip = None
        self.shop = None

    def update(self, member, identity, state, map_id, channel, trip=None, now=None):
        m = self.members[member]
        if identity != m.identity or state not in STATES:
            raise ValueError("Identity/state mismatch")
        if trip != self.trip:
            raise ValueError("Stale or unexpected trip")
        if self.trip and state == "training":
            raise ValueError("Training prohibited until coordinator releases barrier")
        if not self.trip and state in {"training", "idle"}:
            m.training_intent = state == "training"
        m.state, m.map_id, m.channel, m.trip, m.seen = state,map_id,channel,trip,time.monotonic() if now is None else now

    def begin_repot(self, caller, requester, shop, now=None):
        if caller != self.coordinator or requester not in self.members:
            raise ValueError("Only coordinator can establish a shared trip")
        if self.trip:
            return self.trip  # simultaneous low-supply requests coalesce
        if self.blockers(now):
            raise RuntimeError("All required members must be present before departure")
        if any((m.map_id,m.channel) != self.home for m in self.members.values()):
            raise RuntimeError("Verify all members at the agreed home map/channel before departure")
        self.trip, self.shop = uuid.uuid4().hex, shop
        for m in self.members.values():
            m.was_training = m.training_intent
            m.trip = self.trip
            m.state = "traveling"
        return self.trip

    def blockers(self, now=None):
        now = time.monotonic() if now is None else now
        return {k: ("disconnected" if now-m.seen>self.timeout else m.state)
                for k,m in self.members.items() if now-m.seen>self.timeout or m.state in {"failed","disconnected"}}

    def resume(self, caller, now=None):
        if caller != self.coordinator or not self.trip or self.blockers(now):
            raise RuntimeError("Barrier blocked or unauthorized")
        if any(m.state != "ready" or (m.map_id,m.channel) != self.home or m.trip != self.trip for m in self.members.values()):
            raise RuntimeError("Every required member must verify return map/channel and readiness")
        result = {k: "training" if m.was_training else "idle" for k,m in self.members.items()}
        for k,m in self.members.items():
            m.state, m.trip = result[k], None
        self.trip = self.shop = None
        return result
