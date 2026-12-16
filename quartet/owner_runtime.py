"""Isolated observation/input bridge for the ported owner controller engine.

Movement, route execution, chasing and attack scheduling come from owner/.
This bridge supplies current read-only observations and the single normal-input
broker. The original controller, publisher and memory-writing helpers are never
imported or launched. Only Beginner basic combat is enabled at this stage.
"""
import math
import struct
import threading
import time
from types import SimpleNamespace
from .client import Client
from .memory import Changed
from .monsters import Monsters
from .world import World
from .integrity import require_untraced,ExternalDebugger
from .safety import ObservationUnavailable
from .owner.follower import OwnerFollower,RoutePending
from .owner.engine import MotionFailed
from .owner.chase import Chase
from .owner.hunt_patrol import Patrol
from .owner.rope_navigation import prepare_ropes
from .owner.input_scheduler import InputScheduler,read_animation
from .owner import routes
from .owner.portal import PartyActivity,MapConfirmationFailed


class MapChanged(RuntimeError):pass
class ObjectiveTimeout(TimeoutError):pass


def owner_map(record):
    """Adapt the factual catalog to the owner's WZ map representation."""
    tree={}
    for floor in record['floors']:
        tree.setdefault(str(floor['layer']),{}).setdefault(str(floor['group']),{})[str(floor['id'])]=dict(floor)
    return dict(id=record['id'],name=record['name'],foothold=tree,
                ladderRope={str(i):dict(r) for i,r in enumerate(record['ropes'])},
                portal={str(i):dict(p) for i,p in enumerate(record['portals'])},info=record['bounds'])


class LeasedOwnerInputs:
    """Translate the owner's apply contract to the standalone input owner."""
    def __init__(self,broker,guard,basic_key='Control_L'):
        self.broker,self.guard,self.basic_key=broker,guard,basic_key

    def apply(self,action):
        self.guard();now=time.monotonic()
        if action.get('expires_at',now+.15)<=now:self.release();return False
        names=list(action.get('keys',()))
        key=action.get('tap_key') or (action.get('attack_key') or self.basic_key if action.get('attack') else None)
        if key:
            if key=='a' and self.basic_key!='a':raise RuntimeError('Class-skill binding is not enabled for this Beginner adapter')
            self.broker.hold(names+[key],.08);self.broker.release();self.guard()
        if names:self.broker.request('hold',keys=names,seconds=.20)
        else:self.broker.release()
        return True

    def release(self):self.broker.release()
    def __getattr__(self,name):return getattr(self.broker,name)


class OwnerRuntime(PartyActivity,OwnerFollower):
    def __init__(self,client,broker,world=None,check=lambda:None,cancel=None,status=lambda v:None,external_debugger_test=False,basic_key='Control_L'):
        self.client=client;self.world=world or World();self.portal_world=self.world.maps;self.check=check
        self.cancel_event=cancel or threading.Event();self.status_callback=status
        initial=client.read();self.identity=initial.identity;self.process_token=initial.epoch[:2]
        self.reader=client.process;self.base=self.reader.base;self.actor=initial.epoch[2]
        self.external_debugger_test=bool(external_debugger_test)
        self.check_integrity()
        self.args=SimpleNamespace(live=True,jump_height=78,jump_distance=120,no_movement_learning=True,
            navigation_jumps=False,stay_on_platform=False,attack_shape='Melee',hunting_style='Auto',
            reach=75,min_reach=0,efficient_targeting=False,warrior_attack_up=12,warrior_attack_down=12)
        from .inputs import KEYS
        if basic_key not in KEYS or basic_key in {'Left','Right','Up','Down','space','Return','Escape'}:
            raise ValueError('A distinct configured basic-attack binding is required')
        self.inputs=LeasedOwnerInputs(broker,self.guard,basic_key)
        self.combat=Chase(reach=75,cooldown=.8)
        self.scheduler=InputScheduler(self.inputs,pause=.1)
        self.hunting_style=SimpleNamespace(enabled=False)
        self.warrior_skills=SimpleNamespace(rush_followup=False)
        self.report=dict(moves=[],positions=[],attacks=[],attack_inputs=0,external_debugger_test=self.external_debugger_test,
                         normal_damage_economy_validated=False,basic_key=basic_key)
        self.hunting_area=None;self.platform_returning=False;self.movement_learning=None
        self.pending_jump_learning=None;self.movement_attempt=None;self.pending_target=None
        self.monster_tactics=None;self.monster_reader=None;self.engaged=None;self.cycle_target=None
        self.target_retry_until={};self.mage_no_damage_until={};self._failed_routes={}
        self.route_cache={};self.route_requests={};self.route_failures={};self.route_future=None
        self.blocked=set();self.blocked_until={};self.scan_executor=None;self.tracking_executor=None
        self.observed_mobs={};self.objects=set();self.observations_at=0;self.last_prefetch=0
        self.phase='startup';self.began=time.monotonic();self.deadline=math.inf
        self.last_p=None;self.last_attack_sent=False;self.measured_run_speed=140
        self.next_navigation_jump=math.inf;self.navigation_jump_until=0
        self.prefer_aligned_ropes=True;self.flowing_navigation_jumps=True
        self._rope_transition_active=False;self._jump_transition_active=False;self._flowing_jump_before=None
        self.monsters=Monsters(client);self.map={};self.patrol=None
        self.prepare()

    def guard(self):
        if self.cancel_event.is_set():
            self.inputs.release();raise InterruptedError('Standalone movement/combat stopped')
        if time.monotonic()>self.deadline:
            self.inputs.release();raise ObjectiveTimeout('Standalone movement/combat objective timed out')
        try:self.check_integrity()
        except BaseException:
            self.inputs.release();raise
        until=time.monotonic()+6
        while True:
            try:self.check();break
            except ObservationUnavailable:
                self.inputs.release()
                if self.cancel_event.is_set() or time.monotonic()>min(until,self.deadline):raise
                self.cancel_event.wait(.1)
        state=self.client.read()
        if state.identity!=self.identity or state.epoch[:2]!=self.process_token:
            self.inputs.release();raise InterruptedError('Configured character or process changed')
        return state

    def check_integrity(self):
        try:require_untraced(self.reader)
        except ExternalDebugger:
            if not self.external_debugger_test:raise
            # Explicit supervised test mode only. Never attaches, detaches or
            # interacts with the debugger. Damage/economy evidence is excluded.

    def prepare(self):
        observed=self.world.identify(self.client);self.map_id=observed['map_id']
        self.actor=observed['character'].epoch[2]
        self.map=prepare_ropes(owner_map(self.world.maps[self.map_id]))
        self.patrol=Patrol(routes.footholds(self.map['foothold']),min_width=0)
        self.shapes=self.world.shapes[self.map_id]
        self.report['map']=dict(id=self.map_id,name=self.map['name'])
        self.last_p=None;self._failed_routes={};return observed

    def position(self):
        state=self.guard()
        if state.epoch[2]!=self.actor:
            self.inputs.release();raise MapChanged('Character entered another field; observe before continuing')
        if state.foothold:
            shape=struct.unpack('<4i',self.reader.read(state.foothold,16))
            if shape not in self.shapes:self.inputs.release();raise MapChanged('Observed foothold left the verified map')
        self.last_p=dict(x=state.x,y=state.y,encoded_foothold=hex(state.foothold),plain_foothold=hex(state.foothold),
                         foothold_fields_agree=bool(state.foothold),actor=hex(self.actor),hp=state.hp,mp=state.mp)
        return self.last_p

    def keys(self,names=(),attack=False,combat_skill=None):
        state=self.guard()
        if attack and state.job!=0:raise RuntimeError('Only verified Beginner basic combat is enabled')
        if combat_skill:raise RuntimeError('Class skill actions require a validated matching build adapter')
        if self._rope_transition_active:
            self.inputs.apply(dict(keys=tuple(names),attack=False,expires_at=time.monotonic()+.15));self.last_attack_sent=False
            return
        now=time.monotonic();animation=read_animation(self.reader,self.actor)
        self.scheduler.submit(tuple(names),attack,now)
        sent=self.scheduler.dispatch(time.monotonic(),animation)
        if sent:self.scheduler.released_attack(time.monotonic())
        self.last_attack_sent=bool(attack and sent)
        if self.last_attack_sent:
            self.combat.last_attack=time.monotonic()
            if self.scheduler.last_key is None:self.scheduler.last_key=self.inputs.basic_key
        direction='Right' if 'Right' in names else 'Left' if 'Left' in names else None
        if direction:
            if self.phase=='combat' and (animation is None or animation.action!=-1):self.combat.facing=None
            elif self.combat.facing!=direction:self.combat.facing=direction;self.combat.face_since=time.monotonic()

    def tick(self,keys=(),attack=False,combat_skill=None):
        began=time.monotonic()
        try:p=self.position()
        except Changed:self.inputs.release();self.cancel_event.wait(.025);return None
        self.keys(keys,attack,combat_skill)
        self.cancel_event.wait(max(0,(.025 if self._rope_transition_active else .05)-(time.monotonic()-began)))
        return p

    def mob(self,obj):
        m=self.observe_monster(obj)
        return dict(candidate_mob_id=m['instance'],object=hex(obj),species=m['species'],name=m['name'],hp_percent=m['hp_percent'],
                    a=dict(x=m['x'],y=m['y'],plain_foothold=hex(m['foothold_a']),controller=hex(self.reader.qword(obj+0x2b8)-0x20)),
                    b=dict(x=m['predicted_x'],y=m['predicted_y'],plain_foothold=hex(m['foothold_b']),controller=hex(self.reader.qword(obj+0x2c0)-0x20)))

    def refresh_monster_combat(self,obj,mob):
        observed=self.observe_monster(obj)
        self.report['monster_observation']={k:observed[k] for k in ('instance','species','name','hp_percent','dead')}

    def observe_monster(self,obj):
        for attempt in range(3):
            try:return self.monsters.decode(obj)
            except Changed:
                self.inputs.release()
                if attempt==2:raise
                self.guard();self.wait(.01)

    def navigation_opportunity(self,p):
        # Owner Follower navigation does not retarget combat while following a
        # requested route. The standalone session serializes those phases too.
        return None

    def status(self,message,**details):self.status_callback(dict(message=message,**details))

    def wait(self,seconds):
        if self.cancel_event.wait(seconds):raise InterruptedError('Stopped')

    def move_to(self,point,portal=None):return self.go_to(point)

    def cross_portal(self,hop):
        try:return super().cross_portal(hop)
        except (Changed,MapChanged):
            # A transition can invalidate the character during the original
            # portal loop's guard. Reconcile the destination before any retry.
            self.inputs.release();return self.confirm_map(hop['target'])

    def transitioned(self):
        try:
            state=self.guard()
            if state.epoch[2]!=self.actor:return True
            if state.foothold:return struct.unpack('<4i',self.reader.read(state.foothold,16)) not in self.shapes
        except Changed:pass
        return False

    def confirm_map(self,expected):
        self.inputs.release();until=time.monotonic()+8;last='Loading'
        while time.monotonic()<until:
            try:
                self.guard()
                observed=self.world.identify(self.client)
                if observed['map_id']==expected:
                    self.prepare();return
                last='Observed another map: '+str(observed['map_id'])
            except (Changed,ValueError,RuntimeError) as error:last=str(error)
            self.wait(.15)
        raise MapConfirmationFailed('Destination could not be verified: '+last)

    def target_jump_pending(self,obj,mob,previous=None):
        # Never chase a transient airborne target onto a guessed platform.
        return not bool(mob['a'].get('plain_foothold') and int(mob['a']['plain_foothold'],16))

    def warrior_skill_choice(self,*args):
        raise RuntimeError('Warrior skills are outside this configured Beginner/Assassin path')

    def go_to(self,point,seconds=180):
        self.deadline=time.monotonic()+seconds;self.target=dict(x=point[0],y=point[1]);last=None
        try:
            for _ in range(12):
                p=self.position()
                if self.grounded(p) and abs(p['x']-point[0])<=12 and abs(p['y']-point[1])<=12:return self.client.read()
                try:
                    path=self.route(p);self.status_callback(dict(phase='traveling',map=self.map_id,path=path))
                    self.follow(path)
                except RoutePending as error:last=error;self.inputs.release();self.cancel_event.wait(.25)
                except MotionFailed as error:last=error;self.inputs.release();self.cancel_event.wait(.1)
            raise MotionFailed('Owner-engine route recovery exhausted: '+str(last))
        finally:self.inputs.release();self.deadline=math.inf

    def fight_one(self):
        self.deadline=time.monotonic()+120
        try:
            for attempt in range(6):
                p=self.position()
                if not self.grounded(p):
                    self.status('Recovering ground before selecting a hunting target')
                    self.recover_ground();p=self.position()
                self.objects={m['object'] for m in self.monsters.read()['mobs'] if not m['dead']}
                choice=self.choose(p)
                if not choice:return dict(status='no_reachable_target')
                _,obj,mob,path=choice;self.scheduler.set_target((obj,mob['candidate_mob_id']))
                try:
                    if path:self.follow(path,combat=True)
                    before=self.client.read();outcome=self.fight_target(obj,mob);self.inputs.release()
                    after=self.guard();until=time.monotonic()+1.5
                    if outcome=='lifecycle/death marker observed':
                        while after.exp==before.exp and after.level==before.level and time.monotonic()<until:
                            self.wait(.05);after=self.guard()
                    verified=bool(outcome=='lifecycle/death marker observed' and
                                  (after.exp>before.exp or after.level>before.level))
                    return dict(status=outcome,kill_verified=verified,exp_before=before.exp,exp_after=after.exp,
                                level_before=before.level,level_after=after.level,hp=after.hp,
                                normal_damage_economy_validated=False)
                except (MotionFailed,Changed) as error:
                    self.inputs.release();self.route_cache.clear()
                    self.target_retry_until[obj,mob['candidate_mob_id']]=time.monotonic()+20
                    self.status('Replanning target after movement/read recovery',reason=str(error),attempt=attempt+1)
                    self.wait(.15)
            raise MotionFailed('Combat approach recovery exhausted')
        finally:self.inputs.release();self.deadline=math.inf

    def pickup_at(self,point,pickup_key='z'):
        """Visit an observed kill location and reconcile normal pickup inputs.

        Reaching the location is not evidence of collecting a drop. Only the
        inventory and money deltas below establish pickup results.
        """
        from .inventory import Inventory,totals
        from .inputs import KEYS
        if pickup_key not in KEYS or pickup_key in {'Left','Right','Up','Down','space','Return','Escape'}:
            raise ValueError('A distinct configured pickup binding is required')
        before=self.guard();before_items=totals(Inventory(self.client).read())
        try:
            self.go_to(point,seconds=20)
            for _ in range(8):
                self.guard();self.inputs.broker.tap(pickup_key,.06);self.wait(.12)
            after=self.guard();after_items=totals(Inventory(self.client).read())
            return dict(mesos_delta=after.mesos-before.mesos,
                        item_deltas={str(k):after_items.get(k,0)-before_items.get(k,0)
                                     for k in set(before_items)|set(after_items) if after_items.get(k,0)!=before_items.get(k,0)})
        finally:self.inputs.release()
