from dataclasses import replace
import hashlib
from pathlib import Path
import tempfile
import unittest
from quartet.economy import Item, purchase_plan, sale_plan, verify_shop_selection
from quartet.progression import Build, allocation_expected, advancement_verified, assign_zones, stage
from quartet.safety import Observation, ObservationUnavailable, Owner, Watchdog, coherent
from quartet.store import Store
from quartet.team import Protocol, Team, sign
from quartet.runtime import Instance

IDENTITIES={str(i):"world:character:"+str(i) for i in range(4)}
KEYS={k:hashlib.sha256(k.encode()).digest() for k in IDENTITIES}


class Fixture(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"progress.sqlite"
        self.store=Store(self.path)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()


class TeamTests(unittest.TestCase):
    def team(self):
        t=Team(IDENTITIES,"0",40,1)
        for k in IDENTITIES:
            t.update(k,IDENTITIES[k],"idle" if k=="3" else "training",40,1,now=100)
        return t

    def test_four_success_delayed_readiness_idle_preserved(self):
        t=self.team()
        trip=t.begin_repot("0","1",(1013,21),now=101)
        self.assertEqual(t.begin_repot("0","2",(999,99),now=102),trip)
        self.assertEqual(t.shop,(1013,21))
        for k in ("0","1","2"):
            t.update(k,IDENTITIES[k],"ready",40,1,trip,now=103)
        with self.assertRaises(RuntimeError):
            t.resume("0",now=104)
        t.update("3",IDENTITIES["3"],"ready",40,1,trip,now=105)
        self.assertEqual(t.resume("0",now=106),{"0":"training","1":"training","2":"training","3":"idle"})

    def test_failed_disconnected_missing_and_wrong_channel(self):
        for state in ("failed","disconnected"):
            t=self.team()
            t.update("1",IDENTITIES["1"],state,40,1,now=100)
            with self.assertRaises(RuntimeError):
                t.begin_repot("0","2",21,now=101)
        t=self.team()
        self.assertEqual(set(t.blockers(now=131)),set(IDENTITIES))
        with self.assertRaises(RuntimeError):
            t.begin_repot("0","0",21,now=131)
        t=self.team()
        trip=t.begin_repot("0","0",21,now=101)
        for k in IDENTITIES:
            t.update(k,IDENTITIES[k],"ready",40,2 if k=="3" else 1,trip,now=102)
        with self.assertRaises(RuntimeError):
            t.resume("0",now=103)

    def test_stale_trip_identity_and_authority(self):
        t=self.team()
        with self.assertRaises(ValueError):
            t.update("0","imposter","ready",40,1,now=100)
        with self.assertRaises(ValueError):
            t.begin_repot("1","1",21,now=101)
        trip=t.begin_repot("0","1",21,now=101)
        with self.assertRaises(ValueError):
            t.update("0",IDENTITIES["0"],"ready",40,1,"old-trip",now=102)
        with self.assertRaises(ValueError):
            t.update("0",IDENTITIES["0"],"training",40,1,trip,now=102)

    def test_low_supply_preserves_training_intent_and_departure_location(self):
        t=self.team()
        t.update("1",IDENTITIES["1"],"low supplies",40,1,now=101)
        trip=t.begin_repot("0","1",21,now=102)
        for k in IDENTITIES:
            t.update(k,IDENTITIES[k],"ready",40,1,trip,now=103)
        self.assertEqual(t.resume("0",now=104)["1"],"training")
        t=self.team()
        t.update("1",IDENTITIES["1"],"training",41,1,now=101)
        with self.assertRaises(RuntimeError):
            t.begin_repot("0","1",21,now=102)


class ProtocolTests(Fixture):
    def packet(self,seq=1,**changes):
        b=dict(session="session",sender="0",identity=IDENTITIES["0"],seq=seq,sent=100,state="ready")
        b.update(changes)
        return sign(b,KEYS["0"])

    def test_lost_ack_duplicate_and_restart(self):
        p=Protocol(self.store,"session",IDENTITIES,KEYS)
        self.assertTrue(p.receive(self.packet(),101)["fresh"])
        self.assertEqual(p.receive(self.packet(),102)["ack"],1)
        self.assertFalse(p.receive(self.packet(),102)["fresh"])
        self.store.close()
        self.store=Store(self.path)
        p=Protocol(self.store,"session",IDENTITIES,KEYS)
        self.assertFalse(p.receive(self.packet(),103)["fresh"])
        self.assertTrue(p.receive(self.packet(3),104)["fresh"]) # missing seq=2, snapshot repairs loss
        with self.assertRaises(ValueError):
            p.receive(self.packet(2),105)

    def test_expired_future_session_identity_and_tamper(self):
        p=Protocol(self.store,"session",IDENTITIES,KEYS)
        for packet in (self.packet(sent=1),self.packet(sent=110),self.packet(session="old"),self.packet(identity="other")):
            with self.assertRaises(ValueError):
                p.receive(packet,100)
        packet=self.packet()
        packet["body"]["state"]="training"
        with self.assertRaises(ValueError):
            p.receive(packet,100)


class JournalTests(Fixture):
    def test_crash_around_confirmation_never_resends(self):
        self.store.prepare("buy1","c","buy",{"item":0,"mesos":100},{"item":1,"mesos":90})
        sent=[]
        def lost_result():
            sent.append(1)
            raise OSError("Connection lost after keypress")
        with self.assertRaises(OSError):
            self.store.dispatch("buy1",lost_result)
        self.store.close()
        self.store=Store(self.path)
        with self.assertRaises(RuntimeError):
            self.store.dispatch("buy1",lambda:sent.append(1))
        with self.assertRaises(RuntimeError):
            self.store.prepare("buy2","c","buy",{}, {"item":2})
        self.assertFalse(self.store.reconcile("buy1",{"item":0,"mesos":100}))
        self.assertTrue(self.store.reconcile("buy1",{"item":1,"mesos":90}))
        self.assertEqual(sent,[1])

    def test_allocations_and_immutable_checkpoint(self):
        self.store.checkpoint("c","assassin",{"stage":40})
        with self.assertRaises(ValueError):
            self.store.checkpoint("c","hunter",{})
        self.assertEqual(self.store.load("c"),("assassin",{"stage":40}))
        before={"ap":5,"luk":4}
        expected=allocation_expected(before,"luk",5,"ap")
        self.store.prepare("ap1","c","ap",before,expected)
        self.store.dispatch("ap1",lambda:None)
        self.assertFalse(self.store.reconcile("ap1",before))
        self.assertTrue(self.store.reconcile("ap1",expected))


class EconomyTests(unittest.TestCase):
    def test_empty_inventory_insufficient_money_fare(self):
        catalog={1:Item(1,"Apple",10,100)}
        self.assertEqual(purchase_plan(catalog,[],{1:10},0,50,100)[0],[])
        plan,status=purchase_plan(catalog,[],{1:10},80,50,100)
        self.assertEqual(plan,[(1,3,10)])
        self.assertEqual(status,"budget recovery near Amherst")

    def test_actual_prices_limits_and_partial_stacks(self):
        catalog={1:Item(1,"Lemon",310,999)}
        plan,status=purchase_plan(catalog,[(1,1),(1,2)],{1:254},100000,0,100000)
        self.assertEqual([q for _,q,_ in plan],[100,100,51])
        self.assertEqual(status,"supplied")
        self.assertEqual(sum(q*p for _,q,p in plan),251*310)

    def test_sales_partial_multiple_one_and_protected(self):
        catalog={1:Item(1,"Shell",1,100,False),2:Item(2,"Ore",1,100,True)}
        stacks=[(1,2),(1,3),(2,2)]
        self.assertEqual(sale_plan(catalog,stacks,{1:3}),[(0,1,2),(1,1,1)])
        self.assertEqual(sale_plan(catalog,stacks,{1:1}),[(0,1,1)])
        self.assertEqual(sale_plan(catalog,stacks,{1:"all"}),[(0,1,2),(1,1,3)])
        for rules in ({2:"all"},{9:"all"}):
            with self.assertRaises(ValueError):
                sale_plan(catalog,stacks,rules)

    def test_buyback_requires_all_and_quantity_readback(self):
        shop=dict(npc=21,tab="Buy Back",selected=1,quantity=1,price=10)
        with self.assertRaises(ValueError):
            verify_shop_selection(shop,21,1,1,10,100)
        shop["tab"]="All"
        verify_shop_selection(shop,21,1,1,10,100)
        with self.assertRaises(ValueError):
            verify_shop_selection(shop,21,1,2,10,100)


class Inputs:
    def __init__(self):
        self.released=0
        self.sent=0

    def release(self):
        self.released+=1


class SafetyTests(unittest.TestCase):
    obs=Observation("c","build",1,40,1,0,0)

    def test_unstable_memory_bounded_release(self):
        inputs=Inputs()
        counter=[0]
        def read():
            counter[0]+=1
            return replace(self.obs,x=counter[0])
        with self.assertRaises(ObservationUnavailable):
            coherent(read,inputs.release)
        self.assertEqual(counter[0],6)
        self.assertEqual(inputs.released,3)

    def test_portal_loading_during_alignment_no_input(self):
        inputs=Inputs()
        owner=Owner(inputs,"c","build")
        observations=iter([self.obs,self.obs,replace(self.obs,epoch=2,map_id=41),replace(self.obs,epoch=2,map_id=41)])
        with self.assertRaises(ObservationUnavailable):
            owner.act(lambda:next(observations),lambda o:lambda i:setattr(i,"sent",i.sent+1),lambda a,b:True)
        self.assertEqual(inputs.sent,0)
        self.assertGreater(inputs.released,0)

    def test_ld_interruption_manual_clearance_and_stop(self):
        inputs=Inputs()
        alarms=[]
        owner=Owner(inputs,"c","build",lambda:alarms.append(1))
        ld=replace(self.obs,ld=True)
        for observed in (ld,ld,self.obs):
            with self.assertRaises(ObservationUnavailable):
                owner.guard(observed)
        self.assertEqual(alarms,[1])
        with self.assertRaises(ObservationUnavailable):
            owner.manual_ld_clearance(lambda:ld)
        owner.manual_ld_clearance(lambda:self.obs)
        owner.guard(self.obs)
        owner.stop()
        with self.assertRaises(ObservationUnavailable):
            owner.guard(self.obs)

    def test_progress_watchdog(self):
        w=Watchdog(5)
        w.observe((40,1),0)
        w.observe((40,2),4)
        with self.assertRaises(TimeoutError):
            w.observe((40,2),9)


class ProgressTests(unittest.TestCase):
    def test_slowest_and_advancement(self):
        self.assertEqual(stage([10,10,1,10]),40)
        self.assertEqual(stage([5,7,8,6]),1004)
        b=Build("c","fire_poison",(),(),True)
        before=dict(identity="c",level=10,job="Beginner")
        after=dict(identity="c",level=10,job="Magician")
        self.assertTrue(advancement_verified(before,after,b,"Magician"))
        self.assertFalse(advancement_verified(before,before,b,"Magician"))

    def test_custom_area_and_empty_platform(self):
        zones=[dict(id="empty",spawn_count=0),dict(id="populated",spawn_count=5)]
        self.assertEqual(assign_zones(["a","b"],zones,{("b","populated")},{"a":"custom"}),{"a":"custom","b":"populated"})
        with self.assertRaises(ValueError):
            assign_zones(["b"],zones,{("b","empty")},{})

    def test_single_instance_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"lock"
            with Instance(path):
                with self.assertRaises(RuntimeError):
                    with Instance(path):
                        pass
            with Instance(path):
                pass


if __name__=="__main__":
    unittest.main()
