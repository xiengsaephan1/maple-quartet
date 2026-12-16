"""Closed-loop normal-input navigation over observed map geometry."""
import math
import struct
import threading
import time
from .memory import Changed
from .safety import Watchdog


class MotionFailed(RuntimeError):
    pass


class SurfaceChanged(MotionFailed):
    pass


class Transition(RuntimeError):
    def __init__(self,map_id):
        self.map_id=map_id
        super().__init__('Map transitioned to '+str(map_id))


class Navigator:
    def __init__(self,client,world,inputs,model,cancel=None,check=lambda:None,status=lambda value:None,jump='space'):
        self.client,self.world,self.inputs,self.model=client,world,inputs,model
        self.cancel=cancel or threading.Event()
        self.check,self.status,self.jump=check,status,jump
        self.identity=client.read().identity
        self.deadline=0

    def observe(self,map_id):
        if self.cancel.is_set():
            self.inputs.release();raise InterruptedError('Navigation stopped')
        if time.monotonic()>self.deadline:
            self.inputs.release();raise MotionFailed('Navigation objective timed out')
        self.check()
        try:
            recover_until=min(self.deadline,time.monotonic()+.75)
            while True:
                try:
                    s=self.client.read();break
                except (OSError,ValueError):
                    self.inputs.release()
                    if time.monotonic()>=recover_until:
                        raise
                    self.check();self.pause(.04)
            if s.identity!=self.identity:
                raise Changed('Configured character changed')
            if s.foothold:
                floor=struct.unpack('<4i',self.client.process.read(s.foothold,16))
                if floor not in self.world.shapes[map_id]:
                    result=self.world.identify(self.client)
                    if result['map_id']!=map_id:
                        self.inputs.release();raise Transition(result['map_id'])
            return s
        except (OSError,ValueError):
            self.inputs.release()
            raise

    def pause(self,seconds):
        if self.cancel.wait(seconds):
            self.inputs.release();raise InterruptedError('Navigation stopped')

    def align(self,map_id,x,expected_y=None,seconds=6):
        until=min(self.deadline,time.monotonic()+seconds)
        watchdog=Watchdog(1.5);best_distance=math.inf
        while time.monotonic()<until:
            s=self.observe(map_id)
            if abs(s.x-x)<=5:
                self.inputs.release()
                self.pause(.08)
                settled=self.observe(map_id)
                if abs(settled.x-x)>6:
                    continue
                if expected_y is None or abs(settled.y-expected_y)<=8:
                    return settled
                raise SurfaceChanged('Alignment found a different vertical surface')
            best_distance=min(best_distance,abs(s.x-x))
            watchdog.observe(round(best_distance/2))
            self.inputs.hold(['Right' if s.x<x else 'Left'],min(.12,max(.025,abs(s.x-x)/180)))
            self.inputs.release();self.pause(.03)
        self.inputs.release();raise MotionFailed('Alignment failed to make sufficient progress')

    def wait_landing(self,map_id,target,seconds=3,direction=None):
        until=min(self.deadline,time.monotonic()+seconds)
        left_ground=False;previous=None;stable=0
        while time.monotonic()<until:
            s=self.observe(map_id)
            if not s.foothold:
                left_ground=True
            if s.foothold:
                stable=stable+1 if previous and abs(s.y-previous.y)<=2 else 0
                if stable>=2:
                    self.inputs.release()
                    if abs(s.y-target[1])<=8:
                        return self.align(map_id,target[0],target[1])
                    raise SurfaceChanged('Landed on a different observed surface; replan')
            if direction and abs(s.x-target[0])>5:
                self.inputs.hold(['Right' if s.x<target[0] else 'Left'],.08)
            else:
                self.inputs.release();self.pause(.04)
            previous=s
        self.inputs.release();raise MotionFailed('Expected landing was not observed')

    def edge(self,map_id,action):
        kind=action['kind'];target=action['to']
        if kind=='walk':
            return self.align(map_id,*target)
        origin=action['origin']
        self.align(map_id,*origin)
        if kind=='rope':
            initial=self.observe(map_id)
            for adjustment in (0,-7,7):
                self.align(map_id,origin[0]+adjustment,initial.y)
                start=self.observe(map_id);until=min(self.deadline,time.monotonic()+8)
                acquired=False;watchdog=Watchdog(1.8)
                while time.monotonic()<until:
                    self.observe(map_id)
                    self.inputs.hold(['Up']+([self.jump] if not acquired and start.y>max(action['rope']['y1'],action['rope']['y2'])+10 else []),.12)
                    current=self.observe(map_id)
                    if abs(current.x-origin[0])<15 and current.y<start.y-8:
                        acquired=True
                    watchdog.observe((round(current.x/4),round(current.y/4)))
                    if acquired and current.y<=target[1]+12:
                        self.inputs.release()
                        return self.wait_landing(map_id,target,seconds=2)
                    if not acquired and abs(current.x-origin[0])>20:
                        break
                self.inputs.release()
            raise MotionFailed('Rope acquisition/top-out not verified')
        direction='Right' if target[0]>origin[0] else 'Left' if target[0]<origin[0] else None
        keys=[self.jump]
        if kind=='drop' and abs(target[0]-origin[0])<10:
            keys.append('Down')
        elif direction:
            keys.append(direction)
        self.observe(map_id)
        self.inputs.hold(keys,.09)
        self.inputs.release()
        return self.wait_landing(map_id,target,direction=direction)

    def go(self,map_id,target,seconds=90):
        self.deadline=time.monotonic()+seconds
        blocked=set();last=None;failures={}
        try:
            for attempt in range(12):
                s=self.observe(map_id)
                path=self.world.transit(map_id,(s.x,s.y),target,self.model,blocked)
                for action in path:
                    self.status(dict(phase='traveling',map_id=map_id,action=action))
                    try:
                        self.edge(map_id,action)
                    except (MotionFailed,TimeoutError) as error:
                        last=error
                        if 'edge' not in action:
                            raise
                        edge=tuple(action['edge']);failures[edge]=failures.get(edge,0)+1
                        if not isinstance(error,SurfaceChanged) or failures[edge]>=2:
                            blocked.add(edge)
                        break
                else:
                    result=self.observe(map_id)
                    if math.dist((result.x,result.y),target)<=35:
                        return result
                    last=MotionFailed('Final position did not verify')
            raise MotionFailed('Valid approaches exhausted: '+str(last))
        finally:
            self.inputs.release()

    def cross(self,hop):
        source,target=hop['source'],hop['target'];portal=hop['portal']
        for adjustment in (0,-6,6):
            try:
                self.go(source,(portal['x']+adjustment,portal['y']),seconds=90)
            except Transition as change:
                if change.map_id==target:
                    return
                raise
            self.deadline=time.monotonic()+12
            before=self.observe(source)
            if abs(before.x-portal['x'])>14 or abs(before.y-portal['y'])>35:
                raise MotionFailed('Portal alignment readback failed')
            self.inputs.hold(['Up'],.12);self.inputs.release()
            until=time.monotonic()+8
            last=None
            while time.monotonic()<until:
                self.check()
                if self.cancel.is_set():
                    raise InterruptedError('Stopped while portal was loading')
                try:
                    result=self.world.identify(self.client)
                    if result['map_id']==target:
                        return
                    if result['map_id']!=source:
                        raise Transition(result['map_id'])
                except (OSError,ValueError) as error:
                    self.inputs.release();last=error
                self.pause(.1)
            if last:
                # Loading/ambiguous outcome is never a reason to send Up again.
                raise Changed('Portal outcome remains uncertain: '+str(last))
        raise MotionFailed('Portal entry did not occur after bounded verified approaches')

    def travel(self,target):
        blocked=set()
        for _ in range(6):
            initial=self.world.identify(self.client)['map_id']
            if initial==target:
                return
            path=self.world.route(initial,target,blocked)
            for hop in path:
                try:
                    self.cross(hop)
                except MotionFailed:
                    blocked.add((hop['source'],hop['portal']['pn']))
                    break
            else:
                if self.world.identify(self.client)['map_id']==target:
                    return
        raise MotionFailed('Routes exhausted to the agreed destination '+str(target))
