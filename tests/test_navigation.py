from types import SimpleNamespace
import threading
import unittest
from quartet.navigation import Navigator
from quartet.memory import Changed
from quartet.safety import ObservationUnavailable
from quartet.world import World,MotionModel


class Inputs:
    def __init__(self):self.events=[]
    def hold(self,keys,seconds):self.events.append(('hold',tuple(keys)))
    def release(self):self.events.append(('release',))


class NavigationRegressionTests(unittest.TestCase):
    def portal(self,error):
        nav=Navigator.__new__(Navigator);nav.inputs=Inputs();nav.cancel=threading.Event()
        nav.go=lambda *a,**k:None;nav.observe=lambda mid:SimpleNamespace(x=10,y=20)
        calls=[]
        def guard():
            calls.append(1)
            if len(calls)==1:raise error
        nav.check=guard;nav.pause=lambda seconds:None
        nav.world=SimpleNamespace(identify=lambda client:dict(map_id=20));nav.client=None
        return nav,dict(source=10,target=20,portal=dict(x=10,y=20))

    def test_loading_guard_releases_and_waits_without_replaying_up(self):
        for error in (Changed('loading'),ObservationUnavailable('capture loading')):
            nav,hop=self.portal(error);nav.cross(hop)
            self.assertEqual([e for e in nav.inputs.events if e[0]=='hold'],[('hold',('Up',))])
            self.assertGreaterEqual(nav.inputs.events.count(('release',)),2)

    def test_ld_interruption_is_not_swallowed_as_an_os_error(self):
        nav,hop=self.portal(InterruptedError('LD requires human handling'))
        with self.assertRaises(InterruptedError):nav.cross(hop)
        self.assertEqual([e for e in nav.inputs.events if e[0]=='hold'],[('hold',('Up',))])

    def test_safe_landing_does_not_reverse_into_the_edge_for_pixel_alignment(self):
        nav=Navigator.__new__(Navigator);nav.inputs=Inputs();nav.deadline=float('inf')
        states=iter([SimpleNamespace(x=468,y=350,foothold=0),SimpleNamespace(x=479,y=365,foothold=1),SimpleNamespace(x=480,y=365,foothold=1),SimpleNamespace(x=480,y=365,foothold=1)])
        nav.observe=lambda mid:next(states);nav.pause=lambda seconds:None
        nav.settle=lambda mid:SimpleNamespace(x=480,y=365,foothold=1)
        nav.world=SimpleNamespace(floor_at=lambda *args,**kwargs:0,components={1:{0:1}})
        def forbidden(*args):raise AssertionError('Unsafe exact alignment after a valid landing')
        nav.align=forbidden
        self.assertEqual(nav.wait_landing(1,(468,365)).x,480)

    def test_stair_takeoff_is_before_its_connected_solid_face(self):
        world=World();path=world.transit(1,(283,485),(1116,365),MotionModel(75,110))
        first=next(e for e in path if e['kind']=='jump')
        self.assertLess(first['origin'][0],366-12)
        self.assertGreater(first['to'][0],366)
        self.assertEqual(first['to'][1],425)

    def test_touching_a_wall_can_back_away_before_the_next_jump(self):
        world=World();path=world.transit(1,(456,425),(1116,365),MotionModel(75,110))
        self.assertLess(path[0]['to'][0],456)
        self.assertEqual(path[-1]['to'],(1116,365))

    def test_original_foothold_ids_and_layers_are_preserved(self):
        world=World()
        for m in world.maps.values():
            floors=m['floors'];self.assertEqual(len({f['id'] for f in floors}),len(floors))
            self.assertTrue(all('layer' in f and 'group' in f for f in floors))


if __name__=='__main__':unittest.main()
