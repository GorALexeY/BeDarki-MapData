import gzip
import json
import os
import sqlite3
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from collect import collect
from build import tile
from common import Budget
from verify import decoded, xyz, route_handoff_probe
from pmtiles.reader import Reader, MmapSource
from test_collect import XML


@unittest.skipUnless(os.environ.get('TIPPECANOE'), 'Set TIPPECANOE to run real MVT integration checks')
class VectorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        (cls.root / 'test.osm').write_text(XML)
        collect(cls.root / 'test.osm', cls.root / 'collection', {'sha256': 'fixture'}, Budget(min_free_bytes=0))
        tile(cls.root / 'collection', cls.root / 'test.pmtiles', Path(os.environ['TIPPECANOE']), seconds=60)
        cls.file = (cls.root / 'test.pmtiles').open('rb')
        cls.reader = Reader(MmapSource(cls.file))
        cls.header = cls.reader.header()

    @classmethod
    def tearDownClass(cls):
        cls.file.close()
        cls.temp.cleanup()

    def features(self, z, layer):
        data = decoded(self.reader, self.header, xyz(34.9005, 30.3205, z))
        return data.get(layer, {}).get('features', [])

    def test_asphalt_colour_and_relation_remain_one_vector_feature(self):
        roads = [f for f in self.features(14, 'roads') if f['properties']['osm_key'] == 'way/10']
        self.assertEqual(len(roads), 1)
        props = roads[0]['properties']
        self.assertEqual(props['surface'], 'asphalt')
        self.assertEqual(props['colour'], 'red')
        self.assertNotIn('tracktype', props)
        self.assertEqual(len(json.loads(props['route_relations_json'])), 2)

    def test_vector_overview_and_detail_zooms_do_not_overlap(self):
        for z in (10, 11, 12, 13, 14):
            road_ids = {f['id'] for f in self.features(z, 'roads')}
            overview_ids = {f['id'] for f in self.features(z, 'route_overview')}
            self.assertFalse(road_ids & overview_ids)
        self.assertTrue(self.features(11, 'route_overview'))
        self.assertFalse(self.features(14, 'route_overview'))
        self.assertTrue(self.features(14, 'roads'))

    def test_grade_survives_real_mvt_encoding(self):
        f = next(f for f in self.features(14, 'roads') if f['properties']['osm_key'] == 'way/11')
        self.assertEqual(f['properties']['tracktype'], 'grade2')
        self.assertEqual(f['id'], 11 * 8 + 2)

    def test_national_path_footway_and_steps_exist_once_through_handoff(self):
        for ident in (14, 15, 16):
            for z in (11, 12, 13, 14):
                with self.subTest(way=ident, zoom=z):
                    layers = {name: [f for f in self.features(z, name)
                                     if f['properties']['osm_key'] == f'way/{ident}']
                              for name in ('roads', 'route_overview')}
                    self.assertEqual(sum(map(len, layers.values())), 1)
                    self.assertEqual(len(layers['route_overview']), int(z < 13))
                    self.assertEqual(len(layers['roads']), int(z >= 13))

    def test_national_primary_road_has_overview_before_detail_starts(self):
        for z in (6, 7):
            layers = {name: [f for f in self.features(z, name)
                             if f['properties']['osm_key'] == 'way/17']
                      for name in ('roads', 'route_overview')}
            self.assertEqual(sum(map(len, layers.values())), 1)
            self.assertEqual(len(layers['route_overview']), int(z == 6))

    def test_non_national_path_has_single_overview_and_detail_owner(self):
        self.assertNotIn(18*8+2, {f['id'] for f in self.features(11, 'route_overview')})
        for z in (12, 13):
            found={name:[f for f in self.features(z,name) if f['properties']['osm_key']=='way/18'] for name in ('roads','route_overview')}
            self.assertEqual(sum(len(v) for v in found.values()),1)
            self.assertEqual(len(found['route_overview']),int(z<13))

    def test_release_gate_checks_real_encoded_walking_path_handoff(self):
        with sqlite3.connect(self.root / 'collection' / 'objects.sqlite') as db:
            proof = route_handoff_probe(db, self.reader, self.header)
        self.assertTrue(proof['presentInSnapshot'])
        self.assertEqual(proof['osmWay'], 14)
        self.assertEqual([x['layer'] for x in proof['zooms']],
                         ['route_overview', 'route_overview', 'roads'])

    def test_camp_polygon_survives_real_mvt_encoding(self):
        f = self.features(14, 'camps')[0]
        self.assertIn(f['geometry']['type'], ('Polygon', 'MultiPolygon'))
        self.assertEqual(f['properties']['name:he'], 'חניון')


if __name__ == '__main__':
    unittest.main()
