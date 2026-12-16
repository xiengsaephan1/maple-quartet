import json
from pathlib import Path
from types import SimpleNamespace
import threading
import itertools
import unittest
from unittest.mock import patch

from quartet.memory import Changed
from quartet.owner_runtime import OwnerRuntime,LeasedOwnerInputs,owner_map,ObjectiveTimeout
from quartet.owner.engine import same_identity
from quartet.owner.rope_input import grab_keys
from quartet.owner.portal import PartyActivity
from quartet.world import World
from quartet.integrity import ExternalDebugger


class Inputs:
    def __init__(self):self.events=[]
    def release(self):self.events.append(('release',))
    def request(self,op,**values):self.events.append((op,values))
    def hold(self,keys,seconds):self.events.append(('hold',keys,seconds))


class OwnerRuntimeTests(unittest.TestCase):
    def test_rope_key_timing_reused_from_live_owner_sequences(self):
        self.assertEqual(grab_keys(0,True,'Right'),('Right','space'))
        self.assertEqual(grab_keys(.06,True,'Right'),('Right','space','Up'))
        self.assertEqual(grab_keys(.2,False,'Left'),('Up',))

    def test_identity_requires_both_controller_matches(self):
        before=dict(candidate_mob_id=7,a=dict(controller='a'),b=dict(controller='b'))
        self.assertTrue(same_identity(before,before))
        self.assertFalse(same_identity(before,dict(before,b=dict(controller='recycled'))))

    def test_lease_releases_stale_intent_without_sending(self):
        broker=Inputs();inputs=LeasedOwnerInputs(broker,lambda:None)
        self.assertFalse(inputs.apply(dict(keys=['Right'],expires_at=0)))
        self.assertEqual(broker.events,[('release',)])

    def test_attack_and_movement_share_one_broker(self):
        broker=Inputs();inputs=LeasedOwnerInputs(broker,lambda:None)
        inputs.apply(dict(keys=['Left'],attack=True))
        self.assertEqual(broker.events[0],('hold',['Left','Control_L'],.08))
        self.assertEqual(broker.events[-1],('hold',dict(keys=['Left'],seconds=.2)))

    def test_beginner_basic_a_binding_is_not_treated_as_a_class_skill(self):
        broker=Inputs();inputs=LeasedOwnerInputs(broker,lambda:None,basic_key='a')
        inputs.apply(dict(keys=[],attack=True))
        self.assertEqual(broker.events[0],('hold',['a'],.08))

    def test_external_debugger_remains_blocked_by_default(self):
        runtime=OwnerRuntime.__new__(OwnerRuntime);runtime.reader=None;runtime.external_debugger_test=False
        with patch('quartet.owner_runtime.require_untraced',side_effect=ExternalDebugger('attached')):
            with self.assertRaises(ExternalDebugger):runtime.check_integrity()

    def test_explicit_external_debugger_test_does_not_attach_or_detach(self):
        runtime=OwnerRuntime.__new__(OwnerRuntime);runtime.reader=None;runtime.external_debugger_test=True
        with patch('quartet.owner_runtime.require_untraced',side_effect=ExternalDebugger('attached')) as check:
            runtime.check_integrity()
        check.assert_called_once_with(None)

    def test_kill_requires_lifecycle_and_progress_readback(self):
        for outcome,exp,expected in [('lifecycle/death marker observed',2,True),
                                     ('lifecycle/death marker observed',0,False),
                                     ('tracking lost; kill unconfirmed',2,False)]:
            runtime=OwnerRuntime.__new__(OwnerRuntime);runtime.inputs=Inputs()
            runtime.monsters=SimpleNamespace(read=lambda:dict(mobs=[dict(object=7,dead=False)]))
            runtime.position=lambda:dict(x=0,y=0)
            runtime.grounded=lambda p:True
            runtime.choose=lambda p:(0,7,dict(candidate_mob_id=9),[])
            runtime.scheduler=SimpleNamespace(set_target=lambda target:None)
            runtime.client=SimpleNamespace(read=lambda:SimpleNamespace(exp=0,level=1))
            runtime.guard=lambda:SimpleNamespace(exp=exp,level=1,hp=50)
            runtime.fight_target=lambda *args:outcome
            with patch('quartet.owner_runtime.time.monotonic',side_effect=itertools.count(0,10)):
                result=runtime.fight_one()
            self.assertEqual(result['kill_verified'],expected)
            self.assertEqual(runtime.inputs.events[-1],('release',))

    def test_stop_and_objective_timeout_are_distinct(self):
        runtime=OwnerRuntime.__new__(OwnerRuntime);runtime.inputs=Inputs()
        runtime.cancel_event=threading.Event();runtime.deadline=0
        with self.assertRaises(ObjectiveTimeout):runtime.guard()
        runtime.cancel_event.set()
        with self.assertRaises(InterruptedError):runtime.guard()

    def test_loading_during_portal_does_not_replay_input(self):
        runtime=OwnerRuntime.__new__(OwnerRuntime);runtime.inputs=Inputs()
        confirmed=[];runtime.confirm_map=lambda mid:confirmed.append(mid)
        with patch.object(PartyActivity,'cross_portal',side_effect=Changed('loading')):
            runtime.cross_portal(dict(target=40))
        self.assertEqual(confirmed,[40]);self.assertEqual(runtime.inputs.events,[('release',)])

    def test_ld_during_portal_propagates(self):
        runtime=OwnerRuntime.__new__(OwnerRuntime);runtime.inputs=Inputs()
        with patch.object(PartyActivity,'cross_portal',side_effect=InterruptedError('LD')):
            with self.assertRaises(InterruptedError):runtime.cross_portal(dict(target=40))

    def test_monster_retry_releases_before_reading_again(self):
        runtime=OwnerRuntime.__new__(OwnerRuntime);runtime.inputs=Inputs()
        runtime.guard=lambda:None;runtime.wait=lambda seconds:None
        with patch('quartet.owner_runtime.Monsters') as monsters:
            runtime.monsters=monsters.return_value
            runtime.monsters.decode.side_effect=[Changed('torn'),Changed('torn'),dict(instance=7)]
            self.assertEqual(runtime.observe_monster(123),dict(instance=7))
        self.assertEqual(runtime.inputs.events,[('release',),('release',)])

    def test_current_catalog_retains_owner_foothold_identity(self):
        record=World().maps[30];converted=owner_map(record)
        actual={int(key) for layer in converted['foothold'].values() for group in layer.values() for key in group}
        self.assertEqual(actual,{int(f['id']) for f in record['floors']})

    def test_provenance_contains_no_absolute_paths_or_personal_state(self):
        path=Path(__file__).resolve().parents[1]/'quartet/owner/owner-source.json'
        data=json.loads(path.read_text())
        self.assertTrue(data['owner_authorized'])
        for source in data['source_files']:
            self.assertFalse(Path(source['source']).is_absolute())
            self.assertEqual(len(source['sha256']),64)


if __name__=='__main__':unittest.main()
