from pathlib import Path
import json
import sqlite3
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from collect import collect, layer_for, area_expected, minzoom, tile_properties
from common import Budget

XML = '''<osm version="0.6" generator="BeDarki-test">
<node id="1" version="1" lat="30.3200" lon="34.9000"/>
<node id="2" version="1" lat="30.3210" lon="34.9010"/>
<node id="3" version="1" lat="30.3220" lon="34.9000"/>
<node id="4" version="1" lat="30.3230" lon="34.9020"><tag k="natural" v="waterhole"/><tag k="image" v="https://example.org/photo.jpg"/></node>
<node id="5" version="1" lat="31.8" lon="35.2"><tag k="place" v="village"/><tag k="name:he" v="בדיקה"/></node>
<node id="6" version="1" lat="30.3180" lon="34.8990"/>
<node id="7" version="1" lat="30.3190" lon="34.8980"/>
<node id="8" version="1" lat="30.3190" lon="34.9000"/>
<node id="9" version="1" lat="30.3500" lon="34.9400"/>
<way id="10" version="2"><nd ref="1"/><nd ref="2"/><tag k="highway" v="track"/><tag k="surface" v="asphalt"/><tag k="colour" v="red"/><tag k="access:conditional" v="no @ (sunset-sunrise)"/></way>
<way id="11" version="1"><nd ref="2"/><nd ref="3"/><tag k="highway" v="track"/><tag k="tracktype" v="grade2"/><tag k="name" v="untouched"/></way>
<way id="12" version="1"><nd ref="1"/><nd ref="2"/><nd ref="3"/><nd ref="1"/><tag k="tourism" v="camp_site"/><tag k="name:he" v="חניון"/></way>
<way id="13" version="1"><nd ref="1"/><nd ref="3"/><tag k="natural" v="valley"/><tag k="name:he" v="עמק"/></way>
<way id="14" version="1"><nd ref="3"/><nd ref="6"/><tag k="highway" v="path"/></way>
<way id="15" version="1"><nd ref="6"/><nd ref="7"/><tag k="highway" v="footway"/></way>
<way id="16" version="1"><nd ref="7"/><nd ref="8"/><tag k="highway" v="steps"/></way>
<way id="17" version="1"><nd ref="8"/><nd ref="9"/><tag k="highway" v="primary"/></way>
<way id="18" version="1"><nd ref="1"/><nd ref="6"/><tag k="highway" v="path"/></way>
<relation id="100" version="1"><member type="way" ref="10" role="forward"/><member type="way" ref="11" role=""/><member type="way" ref="14" role=""/><member type="way" ref="15" role=""/><member type="way" ref="16" role=""/><member type="way" ref="17" role=""/><tag k="type" v="route"/><tag k="route" v="hiking"/><tag k="ref" v="42"/><tag k="osmc:symbol" v="red:white:red_bar"/></relation>
<relation id="101" version="1"><member type="relation" ref="100" role=""/><tag k="type" v="superroute"/><tag k="route" v="hiking"/><tag k="network" v="nwn"/><tag k="name" v="test national trail"/></relation>
<relation id="102" version="1"><member type="relation" ref="102" role=""/><tag k="type" v="route"/><tag k="route" v="hiking"/></relation>
</osm>'''


class PipelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.pbf = cls.root / 'sample.osm'
        cls.pbf.write_text(XML, encoding='utf-8')
        cls.out = cls.root / 'out'
        cls.report = collect(cls.pbf, cls.out, {'sha256': 'fixture', 'osmTimestamp': '2026-12-01T00:00:00Z'}, Budget(min_free_bytes=0))

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def db(self):
        return sqlite3.connect(self.out / 'objects.sqlite')

    def test_asphalt_not_overwritten_or_guessed_grade(self):
        with self.db() as db:
            tags = json.loads(db.execute("SELECT tags FROM objects WHERE type='way' AND id=10").fetchone()[0])
        self.assertEqual(tags['surface'], 'asphalt')
        self.assertNotIn('tracktype', tags)
        self.assertEqual(tags['access:conditional'], 'no @ (sunset-sunrise)')

    def test_grade2_does_not_invent_surface_or_permission(self):
        f = self.features('roads', 11)[0]
        self.assertEqual(f['properties']['tracktype'], 'grade2')
        self.assertNotIn('surface', f['properties'])
        self.assertNotIn('physical_class', f['properties'])

    def features(self, layer, ident=None):
        values = [json.loads(line) for line in (self.out / (layer + '.geojsonseq')).read_text().splitlines()]
        return [f for f in values if ident is None or f['properties']['osm_id'] == ident]

    def test_same_way_geometry_for_road_and_marking(self):
        roads = self.features('roads', 10)
        self.assertEqual(len(roads), 1)
        self.assertEqual(roads[0]['properties']['colour'], 'red')
        relations = json.loads(roads[0]['properties']['route_relations_json'])
        self.assertEqual({r['id'] for r in relations}, {100, 101})
        self.assertEqual(relations[0]['roles'], ['forward'])
        self.assertEqual(relations[0]['tags']['osmc:symbol'], 'red:white:red_bar')

    def test_overview_exact_geometry_and_nonoverlap(self):
        road = self.features('roads', 11)[0]
        overview = self.features('route_overview', 11)[0]
        self.assertEqual(road['geometry'], overview['geometry'])
        self.assertLess(overview['tippecanoe']['maxzoom'], road['tippecanoe']['minzoom'])

    def test_national_handoff_has_no_gap_for_each_highway_class(self):
        for ident in (10, 11, 14, 15, 16, 17):
            with self.subTest(way=ident):
                road = self.features('roads', ident)[0]
                overview = self.features('route_overview', ident)[0]
                self.assertEqual(overview['tippecanoe']['maxzoom'] + 1,
                                 road['tippecanoe']['minzoom'])
                self.assertEqual(overview['geometry'], road['geometry'])
                for key,value in overview['properties'].items():self.assertEqual(value,road['properties'][key])
                self.assertIn('route_relations_json',road['properties'])
                self.assertNotIn('route_relations_json',overview['properties'])

    def test_unmarked_path_is_deferred_at_overview_but_kept_at_close_scales(self):
        self.assertEqual(self.features('route_overview', 18)[0]['tippecanoe'], {'layer':'route_overview','minzoom':12,'maxzoom':12})
        self.assertEqual(self.features('roads', 18)[0]['tippecanoe']['minzoom'], 13)

    def test_camp_polygon_retained_once(self):
        camp = self.features('camps', 12)
        self.assertEqual(len(camp), 1)
        self.assertEqual(camp[0]['geometry']['type'], 'MultiPolygon')
        self.assertEqual(camp[0]['properties']['name:he'], 'חניון')

    def test_valley_keeps_name_and_shape_without_design(self):
        f = self.features('landforms', 13)[0]
        self.assertEqual(f['properties']['name:he'], 'עמק')
        self.assertNotIn('line-color', f['properties'])

    def test_media_link_preserved_no_photo_download(self):
        f = self.features('water', 4)[0]
        self.assertEqual(f['properties']['image'], 'https://example.org/photo.jpg')

    def test_way_node_refs_and_relation_roles_preserved(self):
        with self.db() as db:
            self.assertEqual(json.loads(db.execute("SELECT refs FROM objects WHERE type='way' AND id=10").fetchone()[0]), [1, 2])
            refs = json.loads(db.execute("SELECT refs FROM objects WHERE type='relation' AND id=100").fetchone()[0])
        self.assertIn(['w', 10, 'forward'], refs)

    def test_cycle_terminates(self):
        self.assertEqual(self.report['counts']['route_cycles'], 1)

    def test_regional_coverage_does_not_clip_west_bank(self):
        self.assertEqual(self.features('places', 5)[0]['geometry']['coordinates'], [35.2, 31.8])

    def test_integrity_and_spatial_query(self):
        with self.db() as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            rows = db.execute('SELECT f.osm_id FROM features f JOIN feature_bounds b USING(fid) WHERE b.minx<=34.902 AND b.maxx>=34.899 AND b.miny<=30.322 AND b.maxy>=30.319').fetchall()
        self.assertIn((10,), rows)

    def test_reserved_tag_collision_kept_in_raw_index(self):
        p = tile_properties('way', 20, {'osm_id': 'bogus', 'surface': 'asphalt'}, [])
        self.assertEqual(p['osm_id'], 20)
        self.assertEqual(p['osm_key'], 'way/20')

    def test_closed_road_stays_line(self):
        self.assertFalse(area_expected({'highway': 'track'}))
        self.assertTrue(area_expected({'tourism': 'camp_site'}))

    def test_unsealed_and_asphalt_tracks_same_data_layer(self):
        for surface in ('asphalt', 'gravel', 'ground'):
            self.assertEqual(layer_for({'highway': 'track', 'surface': surface}), 'roads')

    def test_non_osm_not_fabricated(self):
        self.assertFalse(self.report['productionReady'])
        self.assertNotIn('dem', self.report['layers'])


if __name__ == '__main__':
    unittest.main()
