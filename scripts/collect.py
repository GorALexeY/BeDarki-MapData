"""Lossless source + spatial index + presentation-neutral vector features.

Original tags and relation roles are retained. No passability is invented.
A road and its route-membership metadata have one way geometry.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sqlite3
import time
import osmium
from shapely import from_wkb
from shapely.geometry import shape, mapping
from shapely.prepared import prep
from common import Budget, SCHEMA, atomic_json, compact
from presentation import render_properties

POI_KEYS = {'tourism', 'historic', 'amenity', 'shop', 'office', 'emergency', 'healthcare'}
LANDFORMS = {'valley', 'ridge', 'arete', 'cliff', 'gorge', 'canyon', 'escarpment', 'saddle', 'mountain_range'}
AREAL_KEYS = {'building', 'landuse', 'boundary', 'leisure', 'water', 'area:highway'}
AREAL_NATURAL = {'water', 'wood', 'scrub', 'heath', 'grassland', 'sand', 'wetland', 'bare_rock', 'scree', 'shingle', 'beach', 'glacier'}


def area_expected(tags):
    if tags.get('area') == 'no':
        return False
    if tags.get('area') == 'yes':
        return True
    if tags.get('highway') or tags.get('railway'):
        return False
    return (bool(AREAL_KEYS.intersection(tags)) or tags.get('natural') in AREAL_NATURAL
            or tags.get('tourism') in {'camp_site', 'caravan_site', 'picnic_site'}
            or tags.get('amenity') in {'parking', 'school', 'hospital', 'place_of_worship', 'grave_yard'})


def layer_for(tags):
    if tags.get('highway') or tags.get('railway'):
        return 'roads'
    if tags.get('barrier'):
        return 'barriers'
    if tags.get('aeroway'):
        return 'aeroways'
    if tags.get('landuse') == 'military' or tags.get('military'):
        return 'military'
    if tags.get('natural') in {'peak', 'volcano'}:
        return 'peaks'
    if tags.get('natural') in LANDFORMS:
        return 'landforms'
    if tags.get('place'):
        return 'places'
    if tags.get('tourism') in {'camp_site', 'caravan_site', 'picnic_site'}:
        return 'camps'
    if tags.get('boundary') == 'protected_area' or tags.get('leisure') == 'nature_reserve':
        return 'protected'
    if tags.get('boundary'):
        return 'boundaries'
    if tags.get('waterway') and tags.get('waterway') != 'waterfall':
        return 'waterways'
    if tags.get('natural') in {'water', 'waterhole', 'spring', 'hot_spring'} or tags.get('water'):
        return 'water'
    if tags.get('building'):
        return 'buildings'
    if POI_KEYS.intersection(tags) or tags.get('man_made') in {'water_well', 'water_tap', 'cistern'}:
        return 'poi'
    if tags.get('landuse') or tags.get('natural') in AREAL_NATURAL or tags.get('leisure'):
        return 'landcover'
    if tags.get('power') or tags.get('man_made'):
        return 'details'
    return 'other'


def minzoom(layer, tags, geom_type, geom=None):
    if layer == 'roads':
        h = tags.get('highway', '')
        if h.startswith(('motorway', 'trunk')):
            return 5
        if h.startswith('primary'):
            return 7
        if h.startswith('secondary'):
            return 8
        if h.startswith('tertiary'):
            return 10
        if h in {'track', 'service', 'residential', 'unclassified', 'living_street'}:
            return 12
        return 13
    if layer == 'places':
        return {'country': 2, 'state': 5, 'city': 5, 'town': 7, 'village': 10}.get(tags.get('place'), 13)
    if layer in {'boundaries', 'protected', 'military'}:
        return 7
    if layer == 'waterways':
        return 6 if tags.get('waterway') == 'river' else 8 if tags.get('name') or tags.get('name:he') else 11
    if layer in {'water', 'landcover'} and geom is not None and geom_type in {'Polygon', 'MultiPolygon'}:
        # Geographic area controls display importance only, never height or routing.
        area = geom.area
        return 5 if area >= .002 else 7 if area >= .0002 else 9 if area >= .00001 else 12
    if layer in {'water', 'landcover', 'landforms'}:
        return 10
    if layer == 'buildings':
        return 14
    if layer == 'peaks':
        return 13
    if layer == 'camps':
        return 11
    return 13


def route_index(pbf):
    """Traverse nested route relations with cycle detection; keep roles and tags."""
    relations = {}
    class Read(osmium.SimpleHandler):
        def relation(self, r):
            if r.tags.get('type') in {'route', 'superroute'} and r.tags.get('route') in {'hiking', 'foot', 'road', 'bicycle', 'mtb', 'horse'}:
                relations[r.id] = {'id': r.id, 'tags': dict(r.tags),
                                   'members': [(m.type, m.ref, m.role) for m in r.members]}
    Read().apply_file(str(pbf))
    by_way = defaultdict(dict)
    cycles = set()
    for root in relations.values():
        stack = [(root['id'], frozenset())]
        visited = set()
        while stack:
            ident, ancestors = stack.pop()
            if ident in ancestors:
                cycles.add(ident)
                continue
            if ident in visited:
                continue
            visited.add(ident)
            child = relations.get(ident)
            if child is None:
                continue
            for typ, ref, role in child['members']:
                if typ == 'w':
                    value = by_way[ref].setdefault(root['id'], {'id': root['id'], 'tags': root['tags'], 'roles': []})
                    if role not in value['roles']:
                        value['roles'].append(role)
                elif typ == 'r':
                    stack.append((ref, ancestors | {ident}))
    return {way: [routes[k] for k in sorted(routes)] for way, routes in by_way.items()}, len(cycles)


def tile_properties(typ, ident, tags, routes):
    props = dict(tags)
    # Reserved fields cannot be overwritten by arbitrary OSM tag keys.
    props.update({'osm_type': typ, 'osm_id': ident, 'osm_key': f'{typ}/{ident}'})
    if routes:
        props['route_relations_json'] = compact(routes)
        props['route_count'] = len(routes)
    props.update(render_properties(tags, routes, f'{typ}/{ident}'))
    return props


LABEL_LAYERS = {'poi', 'camps', 'water', 'protected', 'peaks', 'places', 'landforms', 'military'}
# Card/search tags and complete OSM membership live in the source index. Keep
# card properties on labels and the route relation field on detailed roads.
BUILDING_TILE_FIELDS = {'osm_id', 'osm_type', 'osm_key', 'building', 'building:part', 'name', 'name:he', 'name:en'}
ROAD_TILE_FIELDS = {
    'osm_id', 'osm_type', 'osm_key', 'highway', 'railway', 'name', 'name:he', 'name:en',
    'ref', 'surface', 'smoothness', 'tracktype', 'colour', 'osmc:symbol', 'bridge', 'tunnel',
    'layer', 'ford', 'barrier', 'oneway', 'junction', 'access', 'vehicle', 'foot', 'bicycle',
    'motor_vehicle', 'motorcar', '4wd_only', 'sac_scale', 'trail_visibility', 'incline',
    'route_count', 'route_relations_json'
}


def render_feature(feature, geometry_type):
    layer = feature['tippecanoe']['layer']
    props = feature['properties']
    if layer == 'other':
        # No layer in the Android or web style consumes this catch-all geometry.
        # Related cards still get their single named/classified label anchor.
        return None
    if layer == 'roads':
        if geometry_type not in {'LineString', 'MultiLineString'}:
            return None
        fields = {'bd_kind', 'bd_name', 'bd_name_he', 'bd_name_en', 'bd_link', 'bd_layer',
                  'bd_rail', 'bd_class', 'bd_color', 'bd_colours', 'bd_supported'}
        props = {k: v for k, v in props.items() if k in ROAD_TILE_FIELDS or k in fields
                 or k.endswith(':conditional') or k.startswith(('bd_route_', 'bd_slot_'))}
    elif layer == 'buildings':
        if geometry_type not in {'Polygon', 'MultiPolygon'}:
            return None
        props = {k: v for k, v in props.items() if k in BUILDING_TILE_FIELDS}
    return dict(feature, properties=props)


def overview_feature(feature):
    """A compact view of the same way; detailed tiles and the index keep all tags."""
    props=feature['properties'];detail=feature['tippecanoe']['minzoom']
    if feature['tippecanoe']['layer']!='roads' or feature['geometry']['type'] not in {'LineString','MultiLineString'} or not props.get('highway'):
        return None
    memberships=json.loads(props.get('route_relations_json','[]'))
    national=any(r['tags'].get('route') in {'hiking','foot'} and r['tags'].get('network') in {'iwn','nwn'} for r in memberships)
    marked = bool(props.get('bd_colours') or props.get('bd_route_ids'))
    highway = props['highway']
    if national:
        minimum = 5
    elif marked or highway in {'track', 'unclassified'}:
        minimum = 10 if highway in {'track', 'unclassified'} else 11
    elif highway == 'path':
        minimum = 12
    else:
        # Local streets, links and unmarked urban paths start at detail zoom.
        return None
    if detail<=minimum:return None
    keep={'osm_type','osm_id','osm_key','highway','ref','name','name:he','name:en','surface','tracktype','colour','osmc:symbol',
          'access','foot','vehicle','motor_vehicle','motorcar','bridge','tunnel','oneway','4wd_only','sac_scale','trail_visibility',
          'bd_kind','bd_supported','bd_class','bd_color','bd_colours','bd_layer','bd_link','bd_rail'}
    compact_props={k:v for k,v in props.items() if k in keep or k.startswith(('bd_route_','bd_slot_'))}
    return dict(feature,properties=compact_props,tippecanoe={'layer':'route_overview','minzoom':minimum,'maxzoom':detail-1})

def label_feature(typ, ident, layer, geom, props):
    # One anchor from the full geometry, including POIs tagged on buildings.
    if not (props.get('bd_category') or props.get('bd_poi_icon') or
            layer in LABEL_LAYERS and props.get('bd_name')):
        return None
    anchor = geom.representative_point()
    zoom = minzoom(layer, props, 'Point')
    category = props.get('bd_category')
    if category == 'osm_other':
        # The app shows general businesses and services at z15 on overzoomed z14 tiles.
        zoom = 14
    elif category == 'parking':
        zoom = 13
    elif category == 'drinking_water':
        zoom = 14
    elif layer in {'poi', 'camps', 'water'} or category or props.get('bd_poi_icon'):
        zoom = min(12, zoom)
    return {'type': 'Feature', 'id': ident * 8 + {'node': 5, 'way': 6, 'relation': 7}[typ],
            'geometry': {'type': 'Point', 'coordinates': [round(anchor.x, 7), round(anchor.y, 7)]},
            'properties': dict(props, bd_source_layer=layer),
            'tippecanoe': {'layer': 'map_labels', 'minzoom': zoom}}


def clip_to_country(geom, coverage, country):
    """Return the intersection in the original dimension, or None outside."""
    if not country.intersects(geom):
        return None
    if country.covers(geom):
        return geom
    polygon_types = {'Polygon', 'MultiPolygon'}
    line_types = {'LineString', 'MultiLineString'}
    allowed = polygon_types if geom.geom_type in polygon_types else line_types
    clipped = geom.intersection(coverage)
    if clipped.geom_type == 'GeometryCollection':
        from shapely.ops import unary_union
        clipped = unary_union([part for part in clipped.geoms if part.geom_type in allowed])
    if clipped.is_empty or (geom.geom_type in polygon_types and clipped.area == 0):
        return None
    if geom.geom_type in line_types and clipped.length == 0:
        return None
    return clipped


def collect(pbf, output, source, budget=None):
    budget = budget or Budget()
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    db_path = output / 'objects.sqlite.part'
    db_path.unlink(missing_ok=True)
    db = sqlite3.connect(db_path)
    db.executescript('''
        PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-32768;
        CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE objects(type TEXT NOT NULL, id INTEGER NOT NULL, tags TEXT NOT NULL,
            refs TEXT, version INTEGER NOT NULL, timestamp TEXT, PRIMARY KEY(type,id)) WITHOUT ROWID;
        CREATE TABLE features(fid INTEGER PRIMARY KEY, type TEXT NOT NULL, osm_id INTEGER NOT NULL,
            layer TEXT NOT NULL, geometry TEXT NOT NULL, route_relations TEXT NOT NULL);
        CREATE VIRTUAL TABLE feature_bounds USING rtree(fid,minx,maxx,miny,maxy);
        CREATE INDEX features_osm ON features(type,osm_id);
        CREATE INDEX features_layer ON features(layer);
    ''')
    db.execute('INSERT INTO metadata VALUES (?,?)', ('source', compact(source)))
    db.execute('INSERT INTO metadata VALUES (?,?)', ('schema', SCHEMA))
    coverage=shape(json.loads((Path(__file__).resolve().parents[1]/'config/coverage.geojson').read_text())['features'][0]['geometry'])
    country=prep(coverage)
    factory = osmium.geom.WKBFactory()
    routes, cycle_count = route_index(pbf)
    stats = Counter(route_cycles=cycle_count)
    errors = []
    started = time.monotonic()
    streams = {}
    rendered_layers = set()

    def round_coordinates(value):
        # OSM coordinates have 1e-7 degree precision. Remove only binary-float
        # serialization tails; no geographic simplification happens here.
        if isinstance(value, list):
            return [round_coordinates(v) for v in value]
        return round(value, 7) if isinstance(value, float) else value

    def write_feature(typ, ident, tags, geom, area=False):
        if geom.is_empty or not geom.is_valid:
            stats['invalid_or_empty_geometry'] += 1
            return
        clipped = clip_to_country(geom, coverage, country)
        if clipped is None:
            stats['outside_coverage'] += 1
            return
        if clipped is not geom:
            stats['clipped_to_coverage'] += 1
        geom = clipped
        # Do not silently repair geometry into a different geographic object.
        if not geom.is_valid:
            stats['invalid_geometry'] += 1
            if len(errors) < 50:
                errors.append({'type': typ, 'id': ident, 'error': 'invalid_geometry'})
            return
        code = {'node': 1, 'way': 3 if area else 2, 'relation': 4}[typ]
        fid = ident * 8 + code
        layer = layer_for(tags)
        membership = routes.get(ident, []) if typ == 'way' else []
        geometry = json.loads(__import__('shapely').to_geojson(geom))
        geometry['coordinates'] = round_coordinates(geometry['coordinates'])
        db.execute('INSERT INTO features VALUES(?,?,?,?,?,?)', (fid, typ, ident, layer, compact(geometry), compact(membership)))
        x0, y0, x1, y1 = geom.bounds
        db.execute('INSERT INTO feature_bounds VALUES(?,?,?,?,?)', (fid, x0, x1, y0, y1))
        props = tile_properties(typ, ident, tags, membership)
        feature = {'type': 'Feature', 'id': fid, 'geometry': geometry, 'properties': props,
                   'tippecanoe': {'layer': layer, 'minzoom': minzoom(layer, tags, geom.geom_type, geom)}}
        def emit(name, item):
            rendered_layers.add(name)
            if name not in streams:
                streams[name] = (output / (name + '.geojsonseq')).open('w', encoding='utf-8')
            streams[name].write(compact(item) + '\n')
        rendered = render_feature(feature, geometry['type'])
        if rendered is not None:
            emit(layer, rendered)
        else:
            stats['not_rendered_' + layer] += 1
        # A single full-geometry interior anchor, prepared before tile clipping.
        # Labels/icons are never placed on each vertex or each clipped fragment.
        label = label_feature(typ, ident, layer, geom, props)
        if label is not None:
            anchor = label['geometry']['coordinates']
            db.execute('INSERT INTO features VALUES(?,?,?,?,?,?)',
                       (label['id'], typ, ident, 'map_labels', compact(label['geometry']), compact(membership)))
            db.execute('INSERT INTO feature_bounds VALUES(?,?,?,?,?)',
                       (label['id'], anchor[0], anchor[0], anchor[1], anchor[1]))
            emit('map_labels', label)
            stats['features_map_labels'] += 1
        overview=overview_feature(feature)
        if overview is not None:
            # Continue each way's overview until its own detailed geometry starts.
            # Paths/steps start at z13, tracks at z12, and primary roads at z7.
            # A fixed z11 cutoff left a gap for paths and early main-road legs.
            # The original way and its route metadata remain one geometry owner
            # at each zoom; never paint a separately traced route on top of it.
            emit('route_overview', overview)
            stats['features_route_overview'] += 1
        stats['features_' + layer] += 1

    def geometry_error(typ, ident, error):
        stats['geometry_errors'] += 1
        if len(errors) < 50:
            errors.append({'type': typ, 'id': ident, 'error': str(error)[:200]})

    class Handler(osmium.SimpleHandler):
        def store(self, typ, obj, refs=None):
            tags = dict(obj.tags)
            stats['source_' + typ] += 1
            if typ != 'node' or tags:
                db.execute('INSERT INTO objects VALUES(?,?,?,?,?,?)',
                           (typ, obj.id, compact(tags), compact(refs) if refs is not None else None,
                            obj.version, str(obj.timestamp)))
            total = sum(stats.get('source_' + k, 0) for k in ('node', 'way', 'relation'))
            if total % 100000 == 0:
                db.commit()
                budget.check(output)
            return tags

        def node(self, node):
            tags = self.store('node', node)
            if tags:
                try:
                    write_feature('node', node.id, tags, from_wkb(factory.create_point(node)))
                except (osmium.InvalidLocationError, RuntimeError) as error:
                    geometry_error('node', node.id, error)

        def way(self, way):
            tags = self.store('way', way, [n.ref for n in way.nodes])
            if not tags or (way.is_closed() and area_expected(tags)):
                return
            try:
                write_feature('way', way.id, tags, from_wkb(factory.create_linestring(way)))
            except (osmium.InvalidLocationError, RuntimeError) as error:
                geometry_error('way', way.id, error)

        def relation(self, relation):
            self.store('relation', relation, [[m.type, m.ref, m.role] for m in relation.members])

        def area(self, area):
            tags = dict(area.tags)
            if not tags or (area.from_way() and not area_expected(tags)):
                return
            typ = 'way' if area.from_way() else 'relation'
            try:
                write_feature(typ, area.orig_id(), tags, from_wkb(factory.create_multipolygon(area)), area=True)
            except (osmium.InvalidLocationError, RuntimeError) as error:
                geometry_error(typ, area.orig_id(), error)

    try:
        Handler().apply_file(str(pbf), locations=True, idx='sparse_file_array,' + str(output / 'node-locations.idx'))
        db.commit()
        if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise ValueError('SQLite integrity check failed')
        counts = {r[0]: r[1] for r in db.execute('SELECT layer,count(*) FROM features GROUP BY layer')}
        stats['indexed_features'] = sum(counts.values())
        # Missing relation members are expected at the regional cut. They are
        # counted, never replaced by guessed straight lines.
        db.close()
        db = None
        for stream in streams.values():
            stream.close()
        streams.clear()
        db_path.replace(output / 'objects.sqlite')
        report = {'source': source, 'counts': dict(stats), 'layers': counts, 'renderLayers': sorted(rendered_layers),
                  'geometryErrorExamples': errors, 'seconds': round(time.monotonic() - started, 2),
                  'scope': 'complete regional PBF retained; index has tagged nodes, all ways/relations and valid renderable geometry',
                  'productionReady': False}
        atomic_json(output / 'collection-report.json', report)
        return report
    finally:
        for stream in streams.values():
            stream.close()
        if db is not None:
            db.close()
        (output / 'node-locations.idx').unlink(missing_ok=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pbf', type=Path, required=True)
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    collect(a.pbf, a.output, json.loads(a.source.read_text()))
