"""Real country-tile overview checks. Runs after full source/asset verification."""
from pathlib import Path
import sys,json,sqlite3,argparse
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from verify import decoded,xyz
from pmtiles.reader import Reader,MmapSource
from shapely.geometry import shape

a=argparse.ArgumentParser();a.add_argument('--directory',type=Path,required=True);a.add_argument('--database',type=Path,required=True);args=a.parse_args()
report=[]
with sqlite3.connect(args.database) as db,(args.directory/'israel.pmtiles').open('rb') as file:
 reader=Reader(MmapSource(file));header=reader.header()
 def row(sql):return db.execute(sql).fetchone()
 def probe(name,row,zooms,layers):
  if row is None:report.append({'check':name,'presentInSnapshot':False});return
  fid,typ,ident,geometry=row;geometry=shape(json.loads(geometry));point=geometry.interpolate(.5,normalized=True) if geometry.geom_type=='LineString' else geometry.representative_point();checks=[]
  for z,expected in zip(zooms,layers):
   data=decoded(reader,header,xyz(point.x,point.y,z));found={layer:[f for f in data.get(layer,{}).get('features',[]) if f['id']==fid] for layer in set(layers)}
   assert len(found[expected])==1,(name,ident,z,expected,found)
   if len(set(layers))>1:assert sum(len(x) for x in found.values())==1,(name,ident,z,'duplicate geometry owners')
   checks.append({'zoom':z,'layer':expected,'matches':1,'osm_key':found[expected][0]['properties'].get('osm_key')})
  report.append({'check':name,'presentInSnapshot':True,'osm_key':f'{typ}/{ident}','zooms':checks})
 probe('large named water area at country zoom',row("SELECT f.fid,f.type,f.osm_id,f.geometry FROM features f JOIN objects o ON o.type=f.type AND o.id=f.osm_id WHERE f.layer='water' AND json_extract(f.geometry,'$.type') IN ('Polygon','MultiPolygon') AND (json_extract(o.tags,'$.name') LIKE '%ים המלח%' OR json_extract(o.tags,'$.\"name:he\"') LIKE '%ים המלח%') ORDER BY length(f.geometry) DESC LIMIT 1"),[5,6,8],['water']*3)
 probe('named intermittent Paran river',row("SELECT f.fid,f.type,f.osm_id,f.geometry FROM features f JOIN objects o ON o.type=f.type AND o.id=f.osm_id WHERE f.layer='waterways' AND f.type='way' AND f.osm_id=221644463"),[6,8,10,12],['waterways']*4)
 probe('city label at country zoom',row("SELECT f.fid,f.type,f.osm_id,f.geometry FROM features f JOIN objects o ON o.type=f.type AND o.id=f.osm_id WHERE f.layer='map_labels' AND json_extract(o.tags,'$.place')='city' AND (json_extract(o.tags,'$.name') LIKE '%באר שבע%' OR json_extract(o.tags,'$.\"name:he\"') LIKE '%באר שבע%') LIMIT 1"),[5,7,10],['map_labels']*3)
 probe('ordinary track overview and detail have one owner',row("SELECT f.fid,f.type,f.osm_id,f.geometry FROM features f JOIN objects o ON o.type=f.type AND o.id=f.osm_id WHERE f.layer='roads' AND f.type='way' AND f.osm_id=866436621"),[10,11,12,14],['route_overview','route_overview','roads','roads'])
 print(json.dumps({'checks':report,'scope':'actual encoded MVT at representative points of full source geometries; no handset/GPU measurement'},ensure_ascii=False,indent=2))
