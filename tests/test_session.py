import io
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import unittest
from unittest.mock import MagicMock,patch
from quartet.session import Session,validate_config
from quartet.desktop import worker_command
from quartet.store import Store


def character(**kw):
    data=dict(identity='test',level=2,job=0,ap=0,exp=0,dexterity=5,luck=17,hp=66,max_hp=66,mesos=0,channel=1)
    data.update(kw);return SimpleNamespace(**data)


class SessionTests(unittest.TestCase):
    def test_scope_identity_review_and_target_are_required(self):
        config=dict(identity='test',reviewed=True,target=3)
        self.assertEqual(validate_config(config,character(),40),config)
        for changed,map_id in [(dict(identity='other'),40),(dict(reviewed=False),40),(dict(target=11),40),(dict(target=2),40),({},41)]:
            with self.assertRaises(ValueError):validate_config(dict(config,**changed),character(),map_id)

    def test_go_reuses_hunter_allocates_new_ap_then_stops_at_target(self):
        events=[];session=Session(events.append);state=character();session.client=SimpleNamespace(read=lambda:state,process=SimpleNamespace(pid=1,base=0,qword=lambda at:0))
        session.world=SimpleNamespace(identify=lambda c:dict(map_id=40));session.check=lambda:state
        with tempfile.TemporaryDirectory() as directory:
            store=Store(Path(directory)/'progress.sqlite');session.store=store
            try:
                with patch('quartet.session.Inputs') as inputs,patch('quartet.session.OwnerRuntime') as owner,patch('quartet.session.StatUI'),patch('quartet.session.APAllocator') as ap:
                    def fight():state.level=3;state.ap=5;return dict(kill_verified=True)
                    owner.return_value.fight_one.side_effect=fight;owner.return_value.report=dict(attacks=[])
                    def spend():state.ap=0;state.luck+=5;return [1]*5
                    ap.return_value.spend_available.side_effect=spend
                    session.run(dict(identity='test',reviewed=True,target=3))
                    owner.return_value.fight_one.assert_called_once();ap.return_value.spend_available.assert_called_once()
                    inputs.return_value.close.assert_called_once()
                    self.assertTrue(any(e.get('event')=='complete' and e['level']==3 for e in events))
                    self.assertEqual(store.load('test')[1]['ap'],0)
            finally:store.close();session.alarm.close()

    def test_stop_cancels_and_releases_input_owner(self):
        session=Session(lambda value:None);session.inputs=MagicMock();session.stop()
        self.assertTrue(session.cancel.is_set());session.inputs.stop.assert_called_once();session.alarm.close()

    def test_source_worker_command_has_no_shell(self):
        command=worker_command('Native');self.assertIn('--session-worker',command)
        self.assertNotIn('powershell',command);self.assertNotIn('bash',command)
