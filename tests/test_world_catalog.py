from pathlib import PurePosixPath
import json
import unittest
from quartet.world import World,MotionModel


class InstalledCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.world=World()

    def test_catalog_is_bundled_with_current_file_hashes_not_local_profiles(self):
        w=self.world
        self.assertEqual(len(w.sources),4)
        for source in w.sources:
            path=PurePosixPath(source['relative'])
            self.assertFalse(path.is_absolute());self.assertNotIn('..',path.parts)
            self.assertRegex(source['sha256'],r'^[0-9a-f]{64}$')
        data=json.loads(w.path.read_text(encoding='utf-8'))
        self.assertEqual(set(data),{'schema','provenance','sources','maps','items','skills','npcs'})

    def test_opening_route_and_high_eastern_exit_require_climbing(self):
        w=self.world;model=MotionModel(75,110)
        self.assertEqual([e['target'] for e in w.route(1,40)],[10,20,30,40])
        opening=w.transit(30,(-218,217),(1433,-924),model)
        eastern=w.transit(42,(0,274),(2753,-685),model)
        self.assertTrue(any(e['kind']=='rope' for e in opening))
        self.assertTrue(any(e['kind']=='rope' for e in eastern))
        self.assertEqual(eastern[-1]['to'],(2753,-685))

    def test_lucy_supply_route_and_recovery_effects_are_current_data(self):
        w=self.world
        self.assertEqual([e['target'] for e in w.route(42,1013)],[50,1000,1010,1013])
        self.assertTrue(any(s['kind']=='npc' and s['id']==21 for s in w.maps[1013]['spawns']))
        self.assertEqual(w.items[2010001]['hp'],40)
        self.assertEqual(w.items[2000000]['hp'],100)
        self.assertEqual(w.items[2010005]['mp'],150)
        self.assertTrue(all('price' not in item for item in w.items.values()))

    def test_hunting_candidates_have_nonhidden_repeat_spawn_coverage(self):
        for map_id in (40,41,42,1000,1004):
            zones=self.world.hunting_zones(map_id)
            self.assertTrue(zones)
            self.assertTrue(all(z['spawn_count']>0 and z['floors'] for z in zones))
            self.assertTrue(all(not s.get('hidden') and s.get('mobTime',0)>=0 for z in zones for s in z['spawns']))

    def test_invalid_names_are_explicitly_unknown_not_guessed(self):
        for item in self.world.items.values():
            item['name'].encode('utf-8')
            if item.get('name_status')=='unsupported_encoding':self.assertTrue(item['name'].startswith('Unknown item '))
        self.assertEqual(self.world.items[1057087]['name_status'],'unsupported_encoding')


if __name__=='__main__':unittest.main()
