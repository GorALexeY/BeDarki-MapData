from pathlib import Path
import sys, tempfile,json,sqlite3,gzip,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from collect import collect
from mobile_assets import export_search
from common import Budget
from shapely.geometry import shape
class CountryTests(unittest.TestCase):
 def test_foreign_features_are_removed_border_way_is_clipped_and_street_has_typed_index(self):
  xml='''<osm version="0.6"><node id="1" lat="31.25" lon="34.80"><tag k="place" v="city"/><tag k="name" v="באר שבע"/></node><node id="2" lat="31.25" lon="33"/><node id="3" lat="31.26" lon="33"><tag k="place" v="city"/><tag k="name" v="foreign"/></node><node id="4" lat="31.26" lon="34.81"/><way id="20"><nd ref="1"/><nd ref="2"/><tag k="highway" v="primary"/><tag k="name" v="אילת"/></way><way id="21"><nd ref="2"/><nd ref="3"/><tag k="highway" v="primary"/><tag k="ref" v="15"/></way><way id="22"><nd ref="1"/><nd ref="4"/><tag k="highway" v="residential"/><tag k="name" v="אילת"/></way></osm>'''
  with tempfile.TemporaryDirectory()as tmp:
   root=Path(tmp);(root/'source.osm').write_text(xml);source={'sha256':'a'*64,'osmTimestamp':'2026-12-03T00:00:00Z'};collect(root/'source.osm',root/'collection',source,Budget(min_free_bytes=0))
   coverage=shape(json.loads((Path(__file__).resolve().parents[1]/'config/coverage.geojson').read_text())['features'][0]['geometry'])
   with sqlite3.connect(root/'collection/objects.sqlite')as db:
    assert db.execute("select count(*) from features where osm_id=21").fetchone()[0]==0
    assert db.execute("select count(*) from features where osm_id=3").fetchone()[0]==0
    for geo, in db.execute('select geometry from features'):assert coverage.buffer(1e-6).covers(shape(json.loads(geo)))
    export_search(db,root,source)
   (root/'search.sqlite').write_bytes(gzip.decompress((root/'search.sqlite.gz').read_bytes()))
   with sqlite3.connect(root/'search.sqlite')as db:
    assert db.execute("select kind from entries where id='way/22'").fetchone()[0]=='street'
    assert db.execute("select kind from entries where id='node/1'").fetchone()[0]=='city'
