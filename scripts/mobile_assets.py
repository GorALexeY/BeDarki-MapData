"""Compact query index and complete named-trail topology from the SAME snapshot.

These are optional small mobile components, not the technical whole-country
SQLite. Original node IDs prevent invented connections across missing geometry.
"""
from collections import defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata

import osmium
from shapely.geometry import shape
from shapely.strtree import STRtree
from common import compact, digest
from presentation import REGISTRY, category, verified_route


def normalize(text):
    text = unicodedata.normalize('NFKD', str(text or '')).lower()
    text = ''.join(c for c in text if not unicodedata.combining(c))
    return ' '.join(''.join(c if c.isalnum() else ' ' for c in text).split())


def write_gzip(path, value):
    with Path(path).open('wb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', filename='', mtime=0, compresslevel=6) as stream:
        stream.write(compact(value).encode('utf-8'))


def relation_ways(db, ident):
    ways, occurrences, missing, cycles = {}, [], set(), set()
    def visit(rel, ancestors):
        if rel in ancestors:
            cycles.add(rel)
            return
        row = db.execute("SELECT refs FROM objects WHERE type='relation' AND id=?", (rel,)).fetchone()
        if row is None:
            missing.add(rel)
            return
        for typ, ref, role in json.loads(row[0]):
            if typ == 'w':
                entry = ways.setdefault(ref, {'roles': [], 'order': len(ways)})
                if role not in entry['roles']:
                    entry['roles'].append(role)
                occurrences.append({'way': ref, 'role': role})
            elif typ == 'r':
                visit(ref, ancestors | {rel})
    visit(ident, set())
    return ways, occurrences, sorted(missing), sorted(cycles)


def export_trails(db, pbf, output, source):
    approved = []
    by_way = defaultdict(list)
    for entry in REGISTRY:
        ident = entry['relation_id']
        row = db.execute("SELECT tags FROM objects WHERE type='relation' AND id=?", (ident,)).fetchone()
        if row is None:
            continue
        tags = json.loads(row[0])
        if verified_route({'id': ident, 'tags': tags}) is None:
            continue
        ways, occurrences, missing, cycles = relation_ways(db, ident)
        item = {'schema': 'bedarki-trail-v1', 'relationId': ident, 'iconId': entry['icon_id'],
                'sourceTimestamp': source['osmTimestamp'], 'sourceSha256': source['sha256'],
                'tags': tags, 'ways': [], 'occurrences': occurrences,
                'missingRelations': missing, 'relationCycles': cycles, 'missingWays': [],
                'missingCoordinates': 0}
        approved.append((entry, item, ways))
        for way in ways:
            by_way[way].append(item)
    seen = set()
    class Read(osmium.SimpleHandler):
        def way(self, way):
            targets = by_way.get(way.id)
            if targets is None:
                return
            seen.add(way.id)
            segments, current = [], []
            missing = 0
            for node in way.nodes:
                if not node.location.valid():
                    if current:
                        segments.append(current)
                        current = []
                    missing += 1
                    continue
                current.append([node.ref, round(node.lon, 7), round(node.lat, 7)])
            if current:
                segments.append(current)
            parts = [part for part in segments if len(part) >= 2]
            value = {'id': way.id, 'tags': dict(way.tags), 'segments': parts}
            for item in targets:
                item['ways'].append(value)
                item['missingCoordinates'] += missing
    if by_way:
        Read().apply_file(str(pbf), locations=True, idx='flex_mem')
    assets, catalog = [], []
    for entry, item, ways in approved:
        item['ways'].sort(key=lambda w: ways[w['id']]['order'])
        item['missingWays'] = sorted(set(ways) - seen)
        positions = [n for w in item['ways'] for part in w['segments'] for n in part]
        if len(positions) < 2:
            continue
        bounds = [min(n[1] for n in positions), min(n[2] for n in positions),
                  max(n[1] for n in positions), max(n[2] for n in positions)]
        item['bounds'] = bounds
        name = item['tags'].get('name:he') or item['tags'].get('name') or entry['expected_names'][0]
        name_en = item['tags'].get('name:en', '')
        filename = f'trail-{item["relationId"]}.json.gz'
        write_gzip(output / filename, item)
        catalog.append({'relationId': item['relationId'], 'name': name, 'nameEn': name_en,
                        'aliases': entry['expected_names'], 'iconId': entry['icon_id'],
                        'asset': filename, 'bounds': bounds, 'sourceTimestamp': source['osmTimestamp'],
                        'wayCount': len(item['ways']), 'vertexCount': len(positions),
                        'missingWays': len(item['missingWays']), 'missingCoordinates': item['missingCoordinates'],
                        'sha256': digest(output / filename), 'bytes': (output / filename).stat().st_size})
        assets.append((filename, 'known-trail'))
    (output / 'trails.json').write_text(compact({'schema': 'bedarki-trails-v1', 'source': source,
                                               'routes': catalog}), encoding='utf-8')
    assets.append(('trails.json', 'known-trail-catalog'))
    return assets


def export_search(db, output, source):
    staged = output / 'search.sqlite.part'
    staged.unlink(missing_ok=True)
    target = sqlite3.connect(staged)
    target.executescript('''
        PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
        CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL) WITHOUT ROWID;
        CREATE TABLE entries(id TEXT PRIMARY KEY,label TEXT NOT NULL,kind TEXT NOT NULL,
          tokens TEXT NOT NULL,normalized TEXT NOT NULL,lat REAL NOT NULL,lon REAL NOT NULL,locality TEXT NOT NULL DEFAULT '') WITHOUT ROWID;
        CREATE INDEX entries_name ON entries(normalized);
    ''')
    target.execute('INSERT INTO metadata VALUES (?,?)', ('schema', 'bedarki-search-v1'))
    target.execute('INSERT INTO metadata VALUES (?,?)', ('sourceTimestamp', source['osmTimestamp']))
    target.execute('INSERT INTO metadata VALUES (?,?)', ('sourceSha256', source['sha256']))
    settlements=[]
    for tags,geo in db.execute("SELECT o.tags,f.geometry FROM features f JOIN objects o ON o.type=f.type AND o.id=f.osm_id WHERE f.layer='boundaries' AND json_extract(o.tags,'$.admin_level') IN ('8','9')"):
        data=json.loads(tags);name=data.get('name:he') or data.get('name') or data.get('name:en')
        if name:
            geometry=shape(json.loads(geo))
            if geometry.geom_type in ('Polygon','MultiPolygon'):settlements.append((geometry,name))
    tree=STRtree([g for g,n in settlements]) if settlements else None
    count = 0
    seen_places={}
    for typ, ident, layer, text, geo in db.execute("""
        SELECT f.type,f.osm_id,f.layer,o.tags,f.geometry FROM features f
        JOIN objects o ON o.type=f.type AND o.id=f.osm_id
        WHERE f.layer!='map_labels' AND
          (json_extract(o.tags,'$.name') IS NOT NULL OR json_extract(o.tags,'$."name:he"') IS NOT NULL
           OR json_extract(o.tags,'$."name:en"') IS NOT NULL)
        ORDER BY CASE f.type WHEN 'node' THEN 0 WHEN 'way' THEN 1 ELSE 2 END
    """):
        tags = json.loads(text)
        name = tags.get('name:he') or tags.get('name') or tags.get('name:en') or ''
        if not name.strip():
            continue
        geometry = shape(json.loads(geo))
        anchor = geometry.interpolate(.5, normalized=True) if geometry.geom_type == 'LineString' else geometry.representative_point()
        kind = tags.get('place') or (('street' if tags.get('highway') in {'motorway','trunk','primary','secondary','tertiary','residential','unclassified','living_street','service','pedestrian'} else tags.get('highway','place')) if layer=='roads' else 'reserve' if layer == 'protected' else category(tags) or tags.get('natural') or 'place')
        wikidata=tags.get('wikidata')
        if layer=='boundaries' and wikidata in seen_places:
            continue
        if tags.get('place') in {'city','town','village','hamlet'} and wikidata:
            if wikidata in seen_places:
                continue
            seen_places[wikidata]=f'{typ}/{ident}'
        locality=''
        if kind=='street' and tree is not None:
            matches=[settlements[int(i)] for i in tree.query(anchor,predicate='intersects')]
            if matches:locality=min(matches,key=lambda item:item[0].area)[1]
        aliases = normalize(' '.join(str(tags.get(k, '')) for k in ('name', 'name:he', 'name:en', 'name:ru', 'name:ar', 'alt_name', 'short_name', 'ref')))
        target.execute('INSERT OR IGNORE INTO entries VALUES (?,?,?,?,?,?,?,?)',
                       (f'{typ}/{ident}', name[:300], kind[:80], aliases[:3000], normalize(name), anchor.y, anchor.x, locality))
        count += 1
    target.execute('INSERT INTO metadata VALUES (?,?)', ('entries', str(count)))
    target.commit()
    if target.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
        raise ValueError('Compact search index failed integrity check')
    target.close()
    with staged.open('rb') as src, (output / 'search.sqlite.gz').open('wb') as raw:
        with gzip.GzipFile(fileobj=raw, mode='wb', filename='', mtime=0, compresslevel=6) as dst:
            while block := src.read(1024 * 1024):
                dst.write(block)
    staged.unlink()
    return [('search.sqlite.gz', 'compact-search-index')]


def export_mobile_assets(database, pbf, output, source):
    output = Path(output)
    with sqlite3.connect(f'file:{Path(database).resolve()}?mode=ro', uri=True) as db:
        return export_trails(db, pbf, output, source) + export_search(db, output, source)
