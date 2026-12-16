"""Identity-bound AP builds and journaled, readback-verified normal UI inputs."""
from dataclasses import dataclass
import hashlib
import json
import struct
import time
import uuid
from .memory import Changed
from .windows import Windows

STAT_ROOT=0x3918cd0
STAT_TYPES=(0x3223ea0,0x3224010,0x32240e8)
BUTTON_TYPES=(0x32514c0,0x32515c0)
FIELDS=('strength','dexterity','intelligence','luck','ap','sp','level','job')


def snapshot(character):
    return dict(identity=character.identity,**{field:getattr(character,field) for field in FIELDS})


@dataclass(frozen=True)
class AssassinAPBuild:
    identity: str
    reviewed: bool=False

    def rule(self):
        if not self.reviewed or not self.identity:raise ValueError('Reviewed character-bound AP rule required')
        return dict(version=1,path='assassin',dex_target='character_level',remainder='luck')

    def next_field(self,character):
        self.rule()
        if character.identity!=self.identity or character.job not in (0,400,410):
            raise ValueError('Character or job does not match the Assassin AP build')
        if character.ap<0 or not 1<=character.level<=200:raise Changed('Invalid AP/level observation')
        if not character.ap:return None
        return 'dexterity' if character.dexterity<character.level else 'luck'


class StatUI:
    """Tested layout; a hovered typed control authorizes each candidate click."""
    def __init__(self,client,inputs,check=lambda:None,stat_key='s'):
        self.client,self.inputs,self.check=client,inputs,check
        from .inputs import KEYS
        if stat_key not in KEYS or stat_key in {'Left','Right','Up','Down','space','Return','Escape'}:
            raise ValueError('Configured stat-window binding required')
        self.stat_key=stat_key

    def ensure_open(self):
        self.check();p=self.client.process;obj=p.qword(p.base+STAT_ROOT)
        if obj:return self.read()
        self.inputs.tap(self.stat_key,.06);until=time.monotonic()+3
        while time.monotonic()<until:
            self.check()
            if p.qword(p.base+STAT_ROOT):return self.read()
            time.sleep(.05)
        raise Changed('Stat window did not open; no allocation attempted')

    def read(self):
        self.check();p=self.client.process;roots=self.client.roots();obj=p.qword(p.base+STAT_ROOT)
        if obj<65536 or any(p.qword(obj+off)!=p.base+vt for off,vt in zip((0,8,24),STAT_TYPES)):
            raise Changed('Stat window is closed or unsupported')
        if not p.qword(obj+0x40) or (p.wrapper(obj+0x80,4),p.wrapper(obj+0x98,4))!=(185,281):
            raise Changed('Stat window layout is not supported')
        if self.client.roots()!=roots or p.qword(p.base+STAT_ROOT)!=obj or Windows(self.client).read().modal:
            raise Changed('Character, stat window or modal changed')
        return obj

    def gate(self):
        # Read-only observations of the current client's action lock. The AP
        # request handler checks this lock and a 500 ms cooldown before sending.
        p=self.client.process;roots=self.client.roots();context=roots[1]
        p.verify_code(0x2bb4f74,bytes.fromhex('4533c0baf4010000e81f09f8ff'))
        p.verify_code(0x2b358aa,bytes.fromhex('83b99822000000'))
        raw=p.read(context+0x2290,12);busy,stamp,blocked=struct.unpack('<III',raw)
        if busy not in (0,1) or blocked not in (0,1) or p.read(context+0x2290,12)!=raw or self.client.roots()!=roots:
            raise Changed('AP request gate is incoherent')
        return dict(context=context,busy=busy,stamp=stamp,blocked=blocked)

    def wait_ready(self):
        until=time.monotonic()+6;stable_at=None;previous=None
        while time.monotonic()<until:
            self.check();gate=self.gate()
            if gate['busy']==0 and gate['blocked']==0:
                if gate!=previous:stable_at=time.monotonic()
                if stable_at is not None and time.monotonic()-stable_at>=.65:return gate
            else:stable_at=None
            previous=gate;time.sleep(.05)
        raise Changed('AP request remains pending or blocked; no input sent')

    def settled_before(self,before):
        self.ensure_open();gate=self.wait_ready()
        if snapshot(self.client.read())!=before:return None
        # The client has no pending request, its request timestamp has stayed
        # unchanged beyond the cooldown, and authoritative stats remain before.
        return dict(reason='client_quiescent_unchanged_stats',gate=gate)

    def authorize(self,field):
        if field not in ('dexterity','luck'):raise ValueError('This build cannot allocate that stat')
        if self.inputs.viewport()!=(1366,768):raise Changed('Stat controls require the tested 1366x768 viewport')
        obj=self.read();x,y=744,{'dexterity':441,'luck':476}[field]
        self.inputs.move(x,y);time.sleep(.08);self.check()
        p=self.client.process;window=Windows(self.client).read();button=window.handler-8
        if button<65536 or self.read()!=obj:raise Changed('Stat button is unavailable')
        if (any(p.qword(button+off)!=p.base+vt for off,vt in zip((0,8),BUTTON_TYPES)) or
            p.qword(button+0x50)!=obj or p.u32(button+0x38)!={'dexterity':2104,'luck':2106}[field] or
            (p.u32(button+0x48),p.u32(button+0x4c))!=(12,12) or
            p.u32(button+0x5c)!=1 or p.u32(button+0x60)!=1):
            raise Changed('Hovered control is not the enabled requested AP increase button')
        return x,y

    def click_once(self,field,before):
        x,y=self.authorize(field)
        if snapshot(self.client.read())!=before:raise Changed('Character/AP changed before allocation')
        self.inputs.click(x,y)


class APAllocator:
    def __init__(self,client,store,ui,build,check=lambda:None):
        self.client,self.store,self.ui,self.build,self.check=client,store,ui,build,check
        rule=build.rule();store.bind_ap_build(build.identity,rule)
        self.rule_digest=hashlib.sha256(json.dumps(rule,sort_keys=True).encode()).hexdigest()

    def reconcile(self):
        pending=self.store.pending(self.build.identity)
        for action in pending:
            self.check();state=snapshot(self.client.read())
            if action['kind']!='ap' or action['metadata'].get('rule')!=self.rule_digest:
                raise Changed('A different unresolved action requires reconciliation')
            if action['phase']=='prepared':
                if state!=action['before']:raise Changed('Stats changed before the unsent AP request; re-identification required')
                self.store.cancel_prepared(action['id']);continue
            if not self.store.reconcile(action['id'],state):
                evidence=self.ui.settled_before(action['before']) if state==action['before'] else None
                if evidence:
                    self.store.resolve_ap_not_applied(action['id'],state,evidence)
                else:raise Changed('Prior AP outcome remains uncertain; no allocation input repeated')

    def spend_one(self):
        self.reconcile();self.check();character=self.client.read();field=self.build.next_field(character)
        if field is None:return None
        before=snapshot(character);expected=dict(before);expected[field]+=1;expected['ap']-=1
        # Establish a usable control before journaling. Re-authorize after the
        # durable dispatch marker, immediately before sending the one click.
        self.ui.ensure_open();self.ui.wait_ready();self.ui.authorize(field);request=uuid.uuid4().hex
        self.store.prepare(request,self.build.identity,'ap',before,expected,dict(field=field,rule=self.rule_digest))
        self.store.dispatch(request,lambda:self.ui.click_once(field,before))
        until=time.monotonic()+3
        while time.monotonic()<until:
            self.check()
            try:observed=snapshot(self.client.read())
            except Changed:time.sleep(.03);continue
            if self.store.reconcile(request,observed):return dict(field=field,before=before,after=observed)
            if observed!=before:raise Changed('Unexpected stat change; allocation paused without another input')
            time.sleep(.05)
        raise Changed('AP input outcome uncertain; journal retained and no input repeated')

    def spend_available(self):
        results=[]
        for _ in range(1000):
            result=self.spend_one()
            if result is None:return results
            results.append(result)
        raise Changed('AP allocation exceeded its bounded point count')
