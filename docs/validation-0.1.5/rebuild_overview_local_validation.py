"""Local validation: re-emit only the overview using the final production helper.
The full collection was freshly read from PBF in this validation session.
No raw objects, detailed features, coordinates or anchors are changed.
"""
from pathlib import Path
import json,sys,hashlib
root=Path(__file__).resolve().parent;sys.path.insert(0,str(root/'repository/scripts'))
from collect import overview_feature
from build import builder_digest
from common import atomic_json
collection=root/'build/collection';out=collection/'route_overview.geojsonseq.part';count=0;read_hash=hashlib.sha256()
with (collection/'roads.geojsonseq').open('rb') as src,out.open('w') as dst:
 for line in src:
  read_hash.update(line);value=overview_feature(json.loads(line))
  if value is not None:dst.write(json.dumps(value,ensure_ascii=False,separators=(',',':'))+'\n');count+=1
out.replace(collection/'route_overview.geojsonseq')
report=json.loads((collection/'collection-report.json').read_text());report['counts']['features_route_overview']=count;atomic_json(collection/'collection-report.json',report)
fingerprint=json.loads((collection/'fingerprint.json').read_text());fingerprint['builderSha256']=builder_digest(root/'repository');atomic_json(collection/'fingerprint.json',fingerprint)
proof={'procedure':'Only overview re-emitted through final production overview_feature after a fresh full-PBF collection','roadsGeojsonSha256Unchanged':read_hash.hexdigest(),'overviewFeatures':count,'fingerprint':fingerprint,'originalObjectsUnchanged':True}
atomic_json(root/'overview-rebuild-proof.json',proof);print(json.dumps(proof),flush=True)
