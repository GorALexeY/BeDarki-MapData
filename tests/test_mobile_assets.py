import gzip
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from collect import collect
from common import Budget
import mobile_assets

XML='''<osm version="0.6" generator="test">
<node id="1" version="1" lat="30.3" lon="34.9"/>
<node id="2" version="1" lat="30.31" lon="34.91"/>
<node id="3" version="1" lat="30.32" lon="34.92"/>
<way id="10" version="1"><nd ref="1"/><nd ref="2"/><nd ref="3"/><tag k="highway" v="path"/><tag k="name:he" v="מסלול בדיקה"/></way>
<relation id="282071" version="1"><member type="way" ref="10" role="forward"/><tag k="type" v="route"/><tag k="route" v="hiking"/><tag k="network" v="nwn"/><tag k="name" v="שביל ישראל"/></relation>
</osm>'''


class MobileAssetsTests(unittest.TestCase):
    def test_complete_topology_and_small_names_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);(p/'source.osm').write_text(XML)
            source={'sha256':'a'*64,'osmTimestamp':'2026-12-03T00:38:59Z'}
            collect(p/'source.osm',p/'collection',source,Budget(min_free_bytes=0))
            result=mobile_assets.export_mobile_assets(p/'collection/objects.sqlite',p/'source.osm',p,source)
            self.assertIn(('trails.json','known-trail-catalog'),result)
            catalog=json.loads((p/'trails.json').read_text());self.assertEqual(len(catalog['routes']),1)
            route=json.loads(gzip.decompress((p/'trail-282071.json.gz').read_bytes()))
            self.assertEqual([n[0] for n in route['ways'][0]['segments'][0]],[1,2,3])
            self.assertEqual(route['occurrences'],[{'role':'forward','way':10}])
            self.assertEqual(route['missingCoordinates'],0)
            (p/'search.sqlite').write_bytes(gzip.decompress((p/'search.sqlite.gz').read_bytes()))
            with sqlite3.connect(p/'search.sqlite') as db:
                self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
                self.assertEqual(db.execute('SELECT label FROM entries').fetchone()[0],'מסלול בדיקה')




class AreaPoiAnchorTests(unittest.TestCase):
    def test_church_inside_a_building_gets_one_unclipped_anchor_and_exact_emblem(self):
        xml='''<osm version="0.6"><node id="1" lat="31" lon="35"/><node id="2" lat="31" lon="35.001"/><node id="3" lat="31.001" lon="35.001"/><node id="4" lat="31.001" lon="35"/><way id="20"><nd ref="1"/><nd ref="2"/><nd ref="3"/><nd ref="4"/><nd ref="1"/><tag k="building" v="church"/><tag k="amenity" v="place_of_worship"/><tag k="religion" v="christian"/><tag k="name" v="Test Church"/></way></osm>'''
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);(p/'source.osm').write_text(xml)
            collect(p/'source.osm',p/'collection',{'sha256':'a'*64,'osmTimestamp':'2026-12-03T00:38:59Z'},Budget(min_free_bytes=0))
            with sqlite3.connect(p/'collection/objects.sqlite') as db:
                self.assertEqual(db.execute("SELECT count(*) FROM features WHERE layer='buildings'").fetchone()[0],1)
                self.assertEqual(db.execute("SELECT count(*) FROM features WHERE layer='map_labels'").fetchone()[0],1)
                row=json.loads((p/'collection/map_labels.geojsonseq').read_text())
                self.assertEqual(row['properties']['bd_poi_icon'],'poi_s85')
                from shapely.geometry import shape
                polygon=shape(json.loads(db.execute("SELECT geometry FROM features WHERE layer='buildings'").fetchone()[0]))
                self.assertTrue(polygon.contains(shape(row['geometry'])))

if __name__=='__main__':unittest.main()
