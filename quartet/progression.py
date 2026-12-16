"""Route proposal and immutable build contracts; live route intentionally gated."""
from dataclasses import dataclass

OPENING = (1,10,20,30,40)
SUPPLY_ROUTE = (42,50,1000,1010,1013)
PATHS = {"assassin": "Thief", "hunter": "Archer", "fire_poison": "Magician", "crossbowman": "Archer"}


def stage(levels):
    if len(levels)!=4 or any(type(v) is not int or v<1 for v in levels):
        raise ValueError("Four observed levels required")
    level=min(levels)
    if level>=10:
        return "advancement pending verified prerequisites"
    if level>=7:
        return "measure 1000 versus 1004"
    return 1004 if level>=5 else 42 if level>=4 else 41 if level>=2 else 40


@dataclass(frozen=True)
class Build:
    identity: str
    path: str
    ap_steps: tuple
    sp_steps: tuple
    reviewed: bool = False

    def validate(self, identity):
        if self.identity != identity or self.path not in PATHS or not self.reviewed:
            raise ValueError("An identity-bound reviewed build is required")


def allocation_expected(before, field, amount, point_pool):
    if point_pool not in {"ap","sp"} or type(amount) is not int or amount<1 or before[point_pool]<amount or field==point_pool:
        raise ValueError("Invalid allocation")
    after=dict(before)
    after[field]+=amount
    after[point_pool]-=amount
    return after


def advancement_verified(before, after, build, expected_job):
    build.validate(after["identity"])
    return (before["identity"]==after["identity"] and before["level"]>=10 and
            before["job"]=="Beginner" and after["job"]==expected_job==PATHS[build.path])


def assign_zones(members, zones, reachable, custom):
    """Only measured monster coverage and proven transit are eligible."""
    result=dict(custom)
    used=set(custom.values())
    candidates=sorted((z for z in zones if z["spawn_count"]>0),key=lambda z:z["spawn_count"],reverse=True)
    for member in members:
        if member in result:
            continue
        valid=[z for z in candidates if z["id"] not in used and (member,z["id"]) in reachable]
        if not valid:
            raise ValueError("Insufficient covered reachable zones; no empty-platform assignment")
        result[member]=valid[0]["id"]
        used.add(result[member])
    return result
