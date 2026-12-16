import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from quartet.ap import APAllocator,AssassinAPBuild,snapshot,StatUI
from quartet.memory import Changed
from quartet.store import Store


def character(**changes):
    values=dict(identity='test-assassin',job=0,level=2,ap=5,sp=0,strength=4,dexterity=5,intelligence=4,luck=12)
    values.update(changes);return SimpleNamespace(**values)


class UI:
    def __init__(self,client,uncertain=False):self.client=client;self.clicks=[];self.uncertain=uncertain
    def authorize(self,field):return (1,2)
    def ensure_open(self):pass
    def wait_ready(self):pass
    def settled_before(self,before):return None
    def click_once(self,field,before):
        self.clicks.append(field);setattr(self.client.state,field,getattr(self.client.state,field)+1);self.client.state.ap-=1
        if self.uncertain:raise OSError('Acknowledgement lost after successful click')


class APTests(unittest.TestCase):
    def test_closed_stat_window_opens_once_using_configured_key(self):
        state={'object':0};events=[]
        ui=StatUI.__new__(StatUI);ui.check=lambda:None;ui.stat_key='s'
        ui.client=SimpleNamespace(process=SimpleNamespace(base=0,qword=lambda address:state['object']))
        def tap(key,seconds):events.append(key);state['object']=88
        ui.inputs=SimpleNamespace(tap=tap);ui.read=lambda:88
        self.assertEqual(ui.ensure_open(),88);self.assertEqual(ui.ensure_open(),88)
        self.assertEqual(events,['s'])

    def test_unknown_open_stat_type_is_not_toggled_blindly(self):
        ui=StatUI.__new__(StatUI);ui.check=lambda:None
        ui.client=SimpleNamespace(process=SimpleNamespace(base=0,qword=lambda address:88))
        ui.read=lambda:(_ for _ in ()).throw(Changed('Unknown type'))
        with self.assertRaises(Changed):ui.ensure_open()

    def test_level_target_does_not_reduce_existing_dex(self):
        build=AssassinAPBuild('test-assassin',True)
        self.assertEqual(build.next_field(character()),'luck')
        self.assertEqual(build.next_field(character(level=6)),'dexterity')
        self.assertEqual(build.next_field(character(ap=0)),None)

    def test_wrong_identity_class_or_unreviewed_build_rejected(self):
        build=AssassinAPBuild('test-assassin',True)
        for state in (character(identity='another'),character(job=300)):
            with self.assertRaises(ValueError):build.next_field(state)
        with self.assertRaises(ValueError):AssassinAPBuild('test-assassin').next_field(character())

    def setup_allocator(self,folder,state=None,uncertain=False):
        client=SimpleNamespace(state=state or character());client.read=lambda:client.state
        directory=tempfile.TemporaryDirectory();self.addCleanup(directory.cleanup)
        store=Store(Path(directory.name)/'progress.sqlite');self.addCleanup(store.close)
        ui=UI(client,uncertain);allocator=APAllocator(client,store,ui,AssassinAPBuild('test-assassin',True))
        return client,store,ui,allocator

    def test_spends_each_point_with_readback_and_stops_at_zero(self):
        with tempfile.TemporaryDirectory() as folder:
            client,store,ui,allocator=self.setup_allocator(folder)
            result=allocator.spend_available()
            self.assertEqual(ui.clicks,['luck']*5);self.assertEqual(len(result),5)
            self.assertEqual((client.state.ap,client.state.luck,client.state.dexterity),(0,17,5))
            self.assertEqual(store.pending(client.state.identity),[])

    def test_dex_target_reached_then_luk_receives_remaining_ap(self):
        with tempfile.TemporaryDirectory() as folder:
            client,store,ui,allocator=self.setup_allocator(folder,character(level=6))
            allocator.spend_available();self.assertEqual(ui.clicks,['dexterity']+['luck']*4)

    def test_lost_ack_reconciles_on_restart_without_replaying(self):
        with tempfile.TemporaryDirectory() as folder:
            client,store,ui,allocator=self.setup_allocator(folder,uncertain=True)
            with self.assertRaises(OSError):allocator.spend_one()
            self.assertEqual(len(store.pending(client.state.identity)),1)
            ui.uncertain=False
            restarted=APAllocator(client,store,ui,allocator.build)
            restarted.reconcile();self.assertEqual(ui.clicks,['luck'])
            self.assertEqual(store.pending(client.state.identity),[])

    def test_unresolved_before_state_never_authorizes_a_repeat(self):
        with tempfile.TemporaryDirectory() as folder:
            client,store,ui,allocator=self.setup_allocator(folder)
            before=snapshot(client.state);expected=dict(before,ap=4,luck=13)
            store.prepare('pending',client.state.identity,'ap',before,expected,dict(field='luck',rule=allocator.rule_digest))
            store.dispatch('pending',lambda:None)
            with self.assertRaises(Changed):allocator.spend_one()
            self.assertEqual(ui.clicks,[])

    def test_changed_permanent_rule_cannot_replace_saved_build(self):
        with tempfile.TemporaryDirectory() as folder:
            client,store,ui,allocator=self.setup_allocator(folder)
            with self.assertRaises(ValueError):store.bind_ap_build(client.state.identity,dict(path='assassin',dex_target='double_level'))

    def test_settled_unapplied_click_is_retained_and_new_request_is_verified(self):
        with tempfile.TemporaryDirectory() as folder:
            client,store,ui,allocator=self.setup_allocator(folder)
            before=snapshot(client.state);expected=dict(before,ap=4,luck=13)
            store.prepare('suppressed',client.state.identity,'ap',before,expected,dict(field='luck',rule=allocator.rule_digest))
            store.dispatch('suppressed',lambda:None)
            ui.settled_before=lambda state:dict(reason='client_quiescent_unchanged_stats',gate=dict(busy=0,blocked=0,stamp=123,context=456))
            allocator.spend_available()
            phase=store.db.execute('SELECT phase FROM actions WHERE id=?',('suppressed',)).fetchone()[0]
            self.assertEqual(phase,'not_applied');self.assertEqual(ui.clicks,['luck']*5)
            self.assertEqual((client.state.ap,client.state.luck),(0,17))

    def test_pending_client_request_cannot_be_marked_unapplied(self):
        with tempfile.TemporaryDirectory() as folder:
            client,store,ui,allocator=self.setup_allocator(folder)
            before=snapshot(client.state);expected=dict(before,ap=4,luck=13)
            store.prepare('pending',client.state.identity,'ap',before,expected)
            store.dispatch('pending',lambda:None)
            evidence=dict(reason='client_quiescent_unchanged_stats',gate=dict(busy=1,blocked=0))
            with self.assertRaises(ValueError):store.resolve_ap_not_applied('pending',before,evidence)
            self.assertEqual(len(store.pending(client.state.identity)),1)

    def test_restart_after_preparation_resumes_without_dispatching_old_request(self):
        with tempfile.TemporaryDirectory() as folder:
            client,store,ui,allocator=self.setup_allocator(folder)
            before=snapshot(client.state);expected=dict(before,ap=4,luck=13)
            store.prepare('unsent',client.state.identity,'ap',before,expected,dict(field='luck',rule=allocator.rule_digest))
            allocator.spend_available()
            self.assertEqual(store.db.execute('SELECT phase FROM actions WHERE id=?',('unsent',)).fetchone()[0],'cancelled')
            self.assertEqual(ui.clicks,['luck']*5);self.assertEqual(client.state.ap,0)


if __name__=='__main__':unittest.main()
