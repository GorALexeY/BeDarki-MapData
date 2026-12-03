"""Validate a complete candidate without touching the current published release."""
import argparse
from collections import Counter
import gzip
import json
import hashlib
import math
from pathlib import Path
import sqlite3
from pmtiles.reader import Reader, MmapSource, all_tiles
from pmtiles.tile import Compression, TileType
import mapbox_vector_tile
from shapely.geometry import box, shape
from shapely.prepared import prep
from build import verify_assets
from common import SCHEMA, atomic_json
from verify_mobile import verify_mobile


def xyz(lon, lat, zoom=14):
    n = 2**zoom
    lat = max(-85.05112878, min(85.05112878, lat))
    return zoom, max(0, min(n-1, int((lon + 180) / 360 * n))), max(0, min(n-1, int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)))


def buffered_tile_bounds(z, x, y):
    count = 2 ** z
    def lon(tile_x):
        return tile_x / count * 360 - 180
    def lat(tile_y):
        return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * tile_y / count))))
    # Allow for Tippecanoe's buffer at tile edges, not separate outside tiles.
    return lon(x - .125), lat(y + 1.125), lon(x + 1.125), lat(y - .125)


def decoded(reader, header, zxy):
    data = reader.get(*zxy)
    if data is None:
        return {}
    if header['tile_compression'] == Compression.GZIP:
        data = gzip.decompress(data)
    return mapbox_vector_tile.decode(data)


def route_handoff_probe(db, reader, header):
    """Check a real national walking path across the z11/z12/z13 handoff.

    Use a sufficiently long path so grid quantization of sub-meter features
    cannot be mistaken for an absent zoom. The synthetic vector tests cover
    paths, footways, steps and national legs using major roads as well.
    """
    rows = db.execute("""
        SELECT f.fid,f.osm_id,f.geometry,f.route_relations
        FROM features f JOIN objects o ON o.type=f.type AND o.id=f.osm_id
        JOIN feature_bounds b USING(fid)
        WHERE f.layer='roads' AND f.type='way'
          AND json_extract(o.tags,'$.highway')='path'
          AND f.route_relations!='[]'
          AND (b.maxx-b.minx>.003 OR b.maxy-b.miny>.003)
        ORDER BY f.osm_id
    """)
    for fid, ident, geometry, routes in rows:
        membership = json.loads(routes)
        if not any(r['tags'].get('route') in {'hiking', 'foot'}
                   and r['tags'].get('network') in {'iwn', 'nwn'} for r in membership):
            continue
        geometry = json.loads(geometry)
        if geometry['type'] != 'LineString':
            continue
        midpoint = shape(geometry).interpolate(.5, normalized=True)
        proof = {'osmWay': ident, 'presentInSnapshot': True, 'zooms': []}
        for zoom in (11, 12, 13):
            zxy = xyz(midpoint.x, midpoint.y, zoom)
            data = decoded(reader, header, zxy)
            found = {name: [f for f in data.get(name, {}).get('features', [])
                            if f['id'] == fid] for name in ('roads', 'route_overview')}
            expected_layer = 'route_overview' if zoom < 13 else 'roads'
            if sum(len(x) for x in found.values()) != 1 or len(found[expected_layer]) != 1:
                raise ValueError(f'National path {ident} missing or duplicated at zoom {zoom}')
            proof['zooms'].append({'tile': zxy, 'layer': expected_layer, 'matches': 1})
        return proof
    return {'presentInSnapshot': False, 'reason': 'No sufficiently long national walking path in this source'}


def verify(directory, database):
    directory = Path(directory)
    manifest = json.loads((directory / 'manifest.json').read_text())
    if manifest.get('schema') != SCHEMA:
        raise ValueError('Wrong schema')
    verify_assets(directory, manifest)
    # Prove the compressed details index expands to the exact checked database.
    h = hashlib.sha256()
    with gzip.open(directory / 'objects.sqlite.gz', 'rb') as stream:
        while chunk := stream.read(1024 * 1024):
            h.update(chunk)
    from common import digest
    if h.hexdigest() != digest(database):
        raise ValueError('Compressed index and checked database differ')
    if digest(directory / 'israel.osm.pbf') != manifest['source']['sha256']:
        raise ValueError('Retained source differs from build provenance')
    with sqlite3.connect(f'file:{Path(database).resolve()}?mode=ro', uri=True) as db:
        if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('Index integrity failed')
        source = json.loads(db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0])
        if source != manifest['source']:
            raise ValueError('Index and tiles must refer to the same source snapshot')
        counts = {layer: count for layer, count in db.execute('SELECT layer,count(*) FROM features GROUP BY layer')}
        if counts != manifest['layers'] or not counts.get('roads') or not counts.get('poi') or not counts.get('camps'):
            raise ValueError('Missing map categories')
        mobile_proof = verify_mobile(directory, manifest, db) if manifest.get('presentationSchema') == 'bedarki-presentation-v1' else None
        stats = Counter()
        for row, in db.execute("SELECT tags FROM objects WHERE type='way'"):
            tags = json.loads(row)
            for key in ['highway', 'tracktype', 'surface', 'colour', 'osmc:symbol', 'access', 'bridge', 'ford']:
                if key in tags:
                    stats[key] += 1
        with (directory / 'israel.pmtiles').open('rb') as stream:
            get_bytes = MmapSource(stream)
            reader = Reader(get_bytes)
            header = reader.header()
            if header['tile_type'] != TileType.MVT or header['max_zoom'] != 14:
                raise ValueError('Unexpected map format or zoom')
            metadata = reader.metadata()
            actual_layers = {x['id'] for x in metadata['vector_layers']}
            expected_layers = set(manifest.get('renderLayers', counts))
            if not expected_layers <= actual_layers or actual_layers - expected_layers - {'route_overview'}:
                raise ValueError('A collected layer is absent from vector map')
            tile_count = 0
            largest = 0
            country = None
            if manifest.get('renderPolicy') == 'country-clipped-visible-geometry-v1':
                path = Path(__file__).resolve().parents[1] / 'config' / 'coverage.geojson'
                geometry = json.loads(path.read_text())['features'][0]['geometry']
                country = prep(shape(geometry))
            # Scan stored compressed sizes, without decoding every national tile.
            for zxy, data in all_tiles(get_bytes):
                tile_count += 1
                if country is not None and not country.intersects(box(*buffered_tile_bounds(*zxy))):
                    raise ValueError(f'Vector tile lies entirely outside the coverage polygon: {zxy}')
                largest = max(largest, len(data))
                if len(data) > 2 * 1024 * 1024:
                    raise ValueError('Tile exceeds 2 MiB delivery budget')
            if not tile_count:
                raise ValueError('Empty map')
            handoff_proof = route_handoff_probe(db, reader, header)
            # Prove the original reported track has its grade on its own geometry.
            # This national probe is optional only when that way no longer exists
            # in the upstream region. Other category checks above still apply.
            probe = db.execute("SELECT o.tags,f.geometry,f.fid FROM objects o JOIN features f ON o.id=f.osm_id AND o.type=f.type WHERE o.type='way' AND o.id=866436621 AND f.layer='roads'").fetchone()
            proof = {'osmWay': 866436621, 'presentInSnapshot': probe is not None}
            if probe:
                tags, geometry, fid = json.loads(probe[0]), json.loads(probe[1]), probe[2]
                point = geometry['coordinates'][0]
                if geometry['type'] != 'LineString':
                    raise ValueError('Original track geometry changed; inspect national probe')
                zxy = xyz(*point)
                values = decoded(reader, header, zxy).get('roads', {}).get('features', [])
                matches = [x for x in values if x['id'] == fid]
                if len(matches) != 1:
                    raise ValueError('Original track missing or duplicated inside its road tile')
                properties = matches[0]['properties']
                for key in ('highway', 'tracktype', 'surface', 'colour', 'osmc:symbol'):
                    if tags.get(key) != properties.get(key):
                        raise ValueError('Original track tag changed: ' + key)
                proof.update({'tile': zxy, 'featureId': fid, 'tags': {k: tags[k] for k in ('highway','tracktype','surface','colour') if k in tags}, 'sameFeature': True})
    result = {'schema': SCHEMA, 'source': source, 'tileCount': tile_count,
              'largestCompressedTileBytes': largest, 'countryTilesChecked': tile_count if country is not None else 0, 'layers': counts,
              'originalWayTagCounts': dict(stats), 'reportedTrackProbe': proof,
              'nationalPathHandoffProbe': handoff_proof,
              'mobileComponents': mobile_proof,
              'productionReady': False,
              'remainingGates': ['Android source adapter', 'all current overlay/POI classification parity',
                                  'on-phone rendering and first-load tests', 'browser delivery CORS or same-origin free proxy']}
    atomic_json(directory / 'verification.json', result)
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--directory', type=Path, default=Path('dist'))
    p.add_argument('--database', type=Path, required=True)
    a = p.parse_args()
    print(json.dumps(verify(a.directory, a.database), ensure_ascii=False))
