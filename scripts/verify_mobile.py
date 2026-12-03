"""Publication gate for optional mobile components and full trail identities."""
import gzip
import json
import math
from pathlib import Path
import sqlite3
import tempfile
from presentation import verified_route


def bounded_gzip(path, maximum):
    with gzip.open(path, 'rb') as stream:
        raw = stream.read(maximum + 1)
    if len(raw) > maximum:
        raise ValueError('Expanded mobile component exceeds budget')
    return raw


def verify_mobile(directory, manifest, db):
    directory = Path(directory)
    source = manifest['source']
    catalog = json.loads((directory / 'trails.json').read_text())
    if catalog.get('schema') != 'bedarki-trails-v1' or catalog.get('source') != source:
        raise ValueError('Trail catalog and basemap source differ')
    assets = {a['name']: a for a in manifest['assets']}
    checked, vertices = [], 0
    for item in catalog['routes']:
        ident = item['relationId']
        name = f'trail-{ident}.json.gz'
        if item['asset'] != name or name not in assets or assets[name]['sha256'] != item['sha256']:
            raise ValueError('Invalid trail asset identity')
        trail = json.loads(bounded_gzip(directory / name, 32 * 1024 * 1024))
        if trail['schema'] != 'bedarki-trail-v1' or trail['relationId'] != ident or trail['sourceSha256'] != source['sha256']:
            raise ValueError('Trail and map snapshots differ')
        entry = verified_route({'id': ident, 'tags': trail['tags']})
        if entry is None or entry['icon_id'] != item['iconId']:
            raise ValueError('Trail no longer matches the approved identity')
        for way in trail['ways']:
            raw = db.execute("SELECT tags,refs FROM objects WHERE type='way' AND id=?", (way['id'],)).fetchone()
            if raw is None or json.loads(raw[0]) != way['tags']:
                raise ValueError('Trail way tags differ from the country source')
            refs = json.loads(raw[1])
            for segment in way['segments']:
                ids = [n[0] for n in segment]
                if len(ids) < 2:
                    raise ValueError('Empty trail segment')
                starts = [i for i, ref in enumerate(refs) if ref == ids[0]]
                if not any(refs[start:start+len(ids)] == ids for start in starts):
                    raise ValueError('Trail node sequence was invented or joined across a gap')
                for node, lon, lat in segment:
                    if not isinstance(node, int) or node <= 0 or not math.isfinite(lon) or not math.isfinite(lat) or not -180 <= lon <= 180 or not -90 <= lat <= 90:
                        raise ValueError('Invalid trail coordinate')
                vertices += len(segment)
        checked.append(ident)
    raw = bounded_gzip(directory / 'search.sqlite.gz', 64 * 1024 * 1024)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'search.sqlite'
        path.write_bytes(raw)
        with sqlite3.connect(f'file:{path}?mode=ro', uri=True) as search:
            if search.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Mobile search index is corrupt')
            metadata = dict(search.execute('SELECT key,value FROM metadata'))
            if metadata.get('schema') != 'bedarki-search-v1' or metadata.get('sourceSha256') != source['sha256']:
                raise ValueError('Search and map snapshots differ')
            names = search.execute('SELECT count(*) FROM entries').fetchone()[0]
    return {'trailRelations': checked, 'trailVertices': vertices, 'searchEntries': names}
