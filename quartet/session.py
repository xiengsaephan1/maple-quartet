"""Single-character Beginner hunting session; not the four-member milestone."""
import json
from contextlib import redirect_stdout
import math
from pathlib import Path
import queue
import sys
import threading
import time
from .alerts import Alarm
from .ap import APAllocator,AssassinAPBuild,StatUI,STAT_ROOT
from .client import Client
from .inputs import Inputs
from .inventory import Inventory,totals
from .memory import Changed
from .owner_runtime import OwnerRuntime,ObjectiveTimeout
from .owner.engine import MotionFailed
from .runtime import Instance
from .safety import ObservationUnavailable
from .store import Store,settings_dir
from .vision import Monitor
from .windows import Windows
from .world import World


class NeedsHelp(RuntimeError):pass


def validate_config(config,character,map_id):
    if config.get('identity')!=character.identity or not config.get('reviewed'):
        raise ValueError('Identify and bind the displayed character to the reviewed Assassin build first')
    target=config.get('target')
    if type(target) is not int or not character.level<target<=10:
        raise ValueError('Target must exceed the current level and cannot exceed 10 in this release')
    if character.job!=0 or map_id!=40:
        raise ValueError('This release supports Beginner hunting on Snail Hunting Ground I (map 40) only')
    if not .1<=config.get('minimum_hp_fraction',.5)<=.9:raise ValueError('Invalid HP stop threshold')
    return config


class Session:
    def __init__(self,emit):
        self.emit=emit;self.cancel=threading.Event();self.shutdown=threading.Event()
        self.inputs=None;self.client=None;self.monitor=None;self.world=None;self.store=None
        self.alarm=Alarm(flash=lambda value:self.emit(dict(event='flash',enabled=value)),
                         status=lambda value:self.emit(dict(event='alarm',**value)))

    def release(self):
        try:
            if self.inputs:self.inputs.release()
        except Exception:pass # Broker EOF/lease also releases on transport loss.

    def stop(self):
        self.cancel.set()
        try:
            if self.inputs:self.inputs.stop()
        except Exception:pass

    def alert(self,reason):
        self.stop();self.alarm.trigger(reason);self.emit(dict(event='paused',reason=reason))

    def connect(self):
        self.client=Client();self.world=World();self.world.verify_sources(self.client)
        self.store=Store(settings_dir()/'progress.sqlite')
        state=self.client.read();observed=self.world.identify(self.client)
        self.identity=state.identity
        self.monitor=Monitor(self.client.process.pid,self.alert,lambda reason:self.release()).start()
        self.emit(dict(event='identified',identity=state.identity,name=state.name,level=state.level,
                       job=state.job,map=observed['map_id'],channel=state.channel,
                       ap=state.ap,dex=state.dexterity,luk=state.luck,
                       supported=state.job==0 and observed['map_id']==40))

    def check(self):
        if self.cancel.is_set() or self.shutdown.is_set():raise InterruptedError('Stopped')
        until=time.monotonic()+8
        while True:
            try:self.monitor.guard();break
            except ObservationUnavailable:
                self.release()
                if self.cancel.wait(.1) or self.shutdown.is_set():raise InterruptedError('Stopped')
                if time.monotonic()>until:raise
        state=self.client.read()
        if state.identity!=self.identity or state.job!=0:raise NeedsHelp('Configured character or Beginner job changed')
        if state.channel!=self.channel:raise NeedsHelp('Channel changed outside this single-map session')
        if state.hp<max(15,math.ceil(state.max_hp*self.minimum_hp_fraction)):
            raise NeedsHelp('Low HP: reliable automatic potion use is not yet configured in this build')
        if Windows(self.client).read().modal:raise NeedsHelp('An unhandled game modal is open')
        return state

    def run(self,config):
        state=self.client.read();observed=self.world.identify(self.client)
        validate_config(config,state,observed['map_id'])
        self.identity=state.identity;self.channel=state.channel
        self.minimum_hp_fraction=config.get('minimum_hp_fraction',.5)
        self.inputs=Inputs(self.client.process.pid)
        try:
            self.inputs.focus();self.check()
            owner=OwnerRuntime(self.client,self.inputs,self.world,self.check,self.cancel,
                               lambda value:self.emit(dict(event='activity',**value)),
                               external_debugger_test=config.get('external_debugger_test',False),
                               basic_key=config.get('basic_key','a'))
            stat_ui=StatUI(self.client,self.inputs,self.check,config.get('stat_key','s'))
            allocator=APAllocator(self.client,self.store,stat_ui,AssassinAPBuild(self.identity,True),self.check)
            kills=0;failures=0;progress=time.monotonic();began=progress;initial=self.client.read()
            self.emit(dict(event='running',target=config['target'],scope='single Beginner / map 40'))
            while True:
                state=self.check()
                if state.ap:
                    if state.dexterity<state.level and not config.get('experimental_dex',False):
                        raise NeedsHelp('DEX increase needs the experimental DEX option; its control is identified but the branch lacks a live allocation test')
                    results=allocator.spend_available()
                    if self.client.process.qword(self.client.process.base+STAT_ROOT):
                        self.inputs.tap(stat_ui.stat_key,.06)
                        until=time.monotonic()+3
                        while self.client.process.qword(self.client.process.base+STAT_ROOT):
                            self.check()
                            if time.monotonic()>until:raise NeedsHelp('Stat window closure was not verified')
                            self.cancel.wait(.05)
                    self.emit(dict(event='ap',allocated=len(results),ap=self.client.read().ap))
                state=self.check()
                self.store.checkpoint(self.identity,'assassin',dict(level=state.level,exp=state.exp,ap=state.ap,
                                      map=40,channel=state.channel,target=config['target'],phase='hunting'))
                if state.level>=config['target']:
                    self.emit(dict(event='complete',level=state.level,target=config['target'],kills=kills,
                                   ap=state.ap,dex=state.dexterity,luk=state.luck,
                                   message='Target reached; stopped before travel or job advancement'))
                    return
                if time.monotonic()-progress>180:raise NeedsHelp('No verified EXP progress after bounded recovery')
                try:
                    result=owner.fight_one()
                    if result.get('kill_verified'):
                        kills+=1;failures=0;progress=time.monotonic()
                        attacks=owner.report.get('attacks',[])
                        if attacks:
                            last=attacks[-1]
                            try:
                                pickup=owner.pickup_at((last['target_x'],last['target_y']),config.get('pickup_key','z'))
                                self.emit(dict(event='pickup',**pickup))
                            except (MotionFailed,ObjectiveTimeout) as error:
                                self.emit(dict(event='recovery',reason='Pickup approach: '+str(error)))
                    else:
                        failures+=1;self.release();self.cancel.wait(.2)
                except (Changed,MotionFailed,ObjectiveTimeout) as error:
                    failures+=1;self.release();owner.route_cache.clear();self.cancel.wait(.2)
                    self.emit(dict(event='recovery',reason=str(error),attempt=failures))
                if failures>=6:raise NeedsHelp('Hunting recovery exhausted after six attempts')
                state=self.check()
                self.emit(dict(event='progress',level=state.level,exp=state.exp,ap=state.ap,hp=state.hp,
                               max_hp=state.max_hp,mesos=state.mesos,kills=kills,seconds=round(time.monotonic()-began),
                               dex=state.dexterity,luk=state.luck,starting_level=initial.level))
        finally:
            self.release()
            if self.inputs:self.inputs.close();self.inputs=None

    def close(self):
        self.stop()
        if self.monitor:self.monitor.close()
        self.alarm.close()
        if self.store:self.store.close()
        if self.client:self.client.close()


def worker_main():
    output=sys.stdout;lock=threading.Lock();commands=queue.Queue()
    def emit(value):
        with lock:
            output.write(json.dumps(value)+'\n');output.flush()
            if value.get('event') in ('progress','running','complete','paused','failed','stopped'):
                path=settings_dir()/'session-status.json';path.parent.mkdir(parents=True,exist_ok=True)
                temporary=path.with_suffix('.tmp');temporary.write_text(json.dumps(value));temporary.replace(path)
    session=Session(emit);running=threading.Event();seen=set()
    def read_commands():
        try:
            for line in sys.stdin:
                try:command=json.loads(line)
                except ValueError:continue
                if command.get('op')=='stop':session.stop();emit(dict(event='stopped',reason='Stopped'))
                elif command.get('op')=='shutdown':session.shutdown.set();session.stop();return
                elif command.get('op')=='go':
                    request=command.get('request')
                    if not request or request in seen or running.is_set():continue
                    if len(seen)>=100:seen.clear()
                    seen.add(request);running.set();session.cancel.clear();commands.put(command)
                else:commands.put(command)
        finally:session.shutdown.set();session.stop()
    threading.Thread(target=read_commands,daemon=True,name='quartet-stop-control').start()
    try:
        with Instance(settings_dir()/'session-worker.lock'):
            session.connect()
            while not session.shutdown.is_set():
                try:command=commands.get(timeout=.25)
                except queue.Empty:continue
                if command.get('op')=='go':
                    try:
                        with redirect_stdout(sys.stderr):session.run(command['config'])
                    except InterruptedError as error:emit(dict(event='stopped',reason=str(error)))
                    except Exception as error:emit(dict(event='paused',reason=str(error)))
                    finally:running.clear();emit(dict(event='idle'))
                elif command.get('op')=='clear_ld':
                    try:session.monitor.manual_clearance();session.alarm.close();emit(dict(event='ld_cleared'))
                    except Exception as error:emit(dict(event='paused',reason=str(error)))
    except Exception as error:emit(dict(event='failed',reason=str(error)))
    finally:session.close()
