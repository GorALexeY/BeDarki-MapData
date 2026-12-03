"""Build comparable viewport tiles from the real country index, using the production policy."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import sqlite3
import sys

from shapely.geometry import shape, mapping
from shapely.prepared import prep

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build import tile
from collect import clip_to_country, label_feature, minzoom, overview_feature, render_feature, tile_properties
from common import compact
from verify import buffered_tile_bounds, xyz


def sample(database, output, executable):
    output.mkdir(parents=True, exist_ok=True)
    vector = output / "collection"
    vector.mkdir(exist_ok=True)
    for path in vector.glob("*.geojsonseq"):
        path.unlink()
    coverage = shape(json.loads((ROOT / "config" / "coverage.geojson").read_text())["features"][0]["geometry"])
    country = prep(coverage)
    boxes = [buffered_tile_bounds(*xyz(lon, lat, z)) for lat, lon in
             ((29.557, 34.950), (29.533, 35.006), (31.252, 34.790), (32.080, 34.780))
             for z in (11, 12, 14)]
    with sqlite3.connect(f"file:{database.resolve()}?mode=ro", uri=True) as db, ExitStack() as files:
        streams = {}
        seen = set()
        clipped = 0
        for min_x, min_y, max_x, max_y in boxes:
            rows = db.execute("""
                SELECT f.fid, f.type, f.osm_id, f.layer, f.geometry, f.route_relations, o.tags
                FROM feature_bounds AS b CROSS JOIN features AS f CROSS JOIN objects AS o
                WHERE b.minx <= ? AND b.maxx >= ? AND b.miny <= ? AND b.maxy >= ?
                  AND f.fid=b.fid AND f.layer!='map_labels' AND o.type=f.type AND o.id=f.osm_id
            """, (max_x, min_x, max_y, min_y))
            for fid, kind, ident, layer, geometry, memberships, raw_tags in rows:
                if fid in seen:
                    continue
                seen.add(fid)
                original = shape(json.loads(geometry))
                geom = clip_to_country(original, coverage, country)
                if geom is None or not geom.is_valid:
                    continue
                clipped += geom is not original
                tags = json.loads(raw_tags)
                props = tile_properties(kind, ident, tags, json.loads(memberships))
                feature = dict(type="Feature", id=fid, geometry=mapping(geom), properties=props,
                               tippecanoe=dict(layer=layer, minzoom=minzoom(layer, tags, geom.geom_type, geom)))
                for record in (render_feature(feature, geom.geom_type), label_feature(kind, ident, layer, geom, props),
                               overview_feature(feature)):
                    if record is None:
                        continue
                    source_layer = record["tippecanoe"]["layer"]
                    if source_layer not in streams:
                        streams[source_layer] = files.enter_context(
                            (vector / (source_layer + ".geojsonseq")).open("w", encoding="utf-8"))
                    streams[source_layer].write(compact(record) + "\n")
    print(json.dumps(dict(realSourceFeatures=len(seen), clipped=clipped)), flush=True)
    tile(vector, output / "israel.pmtiles", executable)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("tippecanoe", type=Path)
    args = parser.parse_args()
    sample(args.database, args.output, args.tippecanoe)
