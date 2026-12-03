"""Approved BeDarki rendering fields; original OSM tags remain in the source/index.

Ports the two user-approved reference classifiers. No access permission or grade
is inferred from drawing choices. Configuration files contain artwork identities,
not third-party map tiles or geometry.
"""
import json
from pathlib import Path
import re
import unicodedata

CONFIG = Path(__file__).resolve().parents[1] / 'config'
REGISTRY = json.loads((CONFIG / 'routes.json').read_text())['routes']
RULES = json.loads((CONFIG / 'poi_rules.json').read_text())['rules']
ASSIGNMENTS = json.loads((CONFIG / 'verified_poi_assignments.json').read_text())['assignments']
PALETTE = {'red', 'blue', 'green', 'black', 'neutral'}


def lower(value):
    return str(value if value is not None else '').strip().lower()


def name_key(value):
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', str(value or '')).strip()).lower()


def verified_route(relation):
    tags = relation.get('tags', {})
    for entry in REGISTRY:
        if entry['relation_id'] != relation.get('id') or entry.get('field_marking_verified') is not True:
            continue
        if lower(tags.get('type')) not in {'route', 'superroute'} or lower(tags.get('route')) not in {'hiking', 'foot', 'walking'}:
            return None
        names = {name_key(x) for x in entry['expected_names']}
        if not any(name_key(tags.get(k)) in names and name_key(tags.get(k)) for k in ('name', 'name:he', 'name:en')):
            return None
        expected, actual = entry.get('expected_osmc_symbol'), tags.get('osmc:symbol')
        if expected and actual and lower(expected) != lower(actual):
            return None
        return entry
    return None


def match_rule(tags, rule):
    if 'all' in rule:
        return all(match_rule(tags, x) for x in rule['all'])
    if 'any' in rule:
        return any(match_rule(tags, x) for x in rule['any'])
    if 'eq' in rule:
        key, expected = rule['eq']
        return name_key(tags.get(key)) == name_key(expected)
    if 'in' in rule:
        key, expected = rule['in']
        return name_key(tags.get(key)) in {name_key(x) for x in expected}
    if 'exists' in rule:
        return bool(name_key(tags.get(rule['exists'])))
    raise ValueError('Unknown approved POI rule')


def poi_icon(tags, osm_key):
    assignment = ASSIGNMENTS.get(osm_key)
    if assignment and any(name_key(tags.get(k)) in {name_key(x) for x in assignment['expected_names']}
                          and name_key(tags.get(k)) for k in ('name', 'name:he', 'name:en')):
        return assignment['icon_id']
    for rule in sorted(RULES, key=lambda x: (-x['priority'], x['icon_id'])):
        if match_rule(tags, rule['when']):
            return rule['icon_id']
    return ''


def trail_class(tags, memberships):
    h, surface, raw_grade = (lower(tags.get(k)) for k in ('highway', 'surface', 'tracktype'))
    grade = int(raw_grade[-1]) if re.fullmatch('grade[1-5]', raw_grade) else 0
    grade_status = 'known' if grade else 'unrecognized' if raw_grade else 'missing'
    direct = bool(str(tags.get('colour', '')).strip())
    colours, source = set(), 'none'
    if direct:
        source = 'suppressed' if lower(tags['colour']) == 'transparent' else 'way'
        if source != 'suppressed':
            colours.update(x.strip() for x in lower(tags['colour']).split(';') if x.strip())
    else:
        for membership in memberships:
            t = membership.get('tags', {})
            if (lower(t.get('type')), lower(t.get('route')), lower(t.get('network'))) != ('route', 'hiking', 'lwn'):
                continue
            if lower(t.get('colour')) == 'transparent':
                continue
            local = {x.strip() for x in lower(t.get('colour')).split(';') if x.strip()}
            fields = str(t.get('osmc:symbol', '')).split(':')
            stripe = re.fullmatch('(red|blue|green|black)_stripe', fields[2]) if len(fields) > 2 else None
            colours.update(local or ({stripe[1]} if stripe else set()))
        if colours:
            source = 'local_relation'
    reason, kind = '', ''
    if h == 'path':
        kind = 'footpath'
    elif h == 'track':
        if surface == 'asphalt':
            kind = 'track_asphalt'
        elif re.match(r'^(paved|concrete|paving_stones|sett|cobblestone|metal|wood|chipseal)(:|$)', surface):
            reason = 'other_hard_surface_not_designed'
        else:
            kind = f'track_grade{grade}' if grade else 'track_unknown'
    elif h == 'unclassified' and surface == 'asphalt':
        if colours:
            reason = 'coloured_unclassified_not_designed'
        else:
            kind = 'unclassified_asphalt'
    else:
        reason = 'outside_design_scope'
    if len(colours) > 1:
        reason = 'multiple_colours_adapter_required'
    elif any(c not in PALETTE or c == 'neutral' for c in colours):
        reason = 'unsupported_colour'
    colour = next(iter(colours)) if len(colours) == 1 and not reason.startswith(('multiple_', 'unsupported_')) else 'neutral'
    supported = bool(kind and not reason)
    return {'bd_supported': supported, 'bd_class': kind, 'bd_color': colour,
            'bd_pattern': f'{kind}_{colour}' if supported else '', 'bd_grade': grade,
            'bd_grade_status': grade_status, 'bd_surface': surface,
            'bd_colour_source': source, 'bd_colours': ';'.join(sorted(colours)), 'bd_reason': reason}


def category(tags):
    tourism,natural,historic,amenity,leisure,water,manmade = (tags.get(k,'') for k in ('tourism','natural','historic','amenity','leisure','water','man_made'))
    details = any(v for k,v in tags.items() if k.startswith(('name','description','wikipedia','image','wikimedia','ref:IL:inature')))
    if amenity=='fuel':return 'fuel'
    if tourism in {'camp_site','caravan_site','picnic_site'}:return tourism
    if tourism in {'alpine_hut','wilderness_hut'} or amenity=='shelter':return 'shelter'
    if leisure=='picnic_table' or amenity=='picnic':return 'picnic_site'
    if amenity=='drinking_water' or manmade=='water_tap' and tags.get('drinking_water')=='yes':return 'drinking_water'
    if natural in {'spring','hot_spring'}:return 'spring'
    if manmade=='water_well':return 'well'
    if manmade=='cistern':return 'cistern'
    if tags.get('waterway')=='waterfall':return 'waterfall'
    if natural=='waterhole' or water=='stream_pool':return 'waterhole'
    if leisure in {'swimming_area','bathing_place'} or tags.get('sport')=='swimming' and natural=='water':return 'swimming'
    if amenity=='fountain' or manmade=='water_tap':return 'fountain'
    if (natural=='water' or water in {'pond','lake','reservoir'}) and details:return 'water_body'
    if historic=='archaeological_site':return 'archaeological'
    if historic in {'ruins','monument','memorial'}:return historic
    if historic and historic not in {'no','false','boundary_stone'}:return 'historic'
    if natural=='cave_entrance':return 'cave'
    if tourism in {'viewpoint','attraction','museum','artwork','information'}:return tourism
    if natural in {'rock','stone','arch'} and details:return 'rock'
    if natural in {'tree','flowers'} and details:return 'natural_site'
    if tags.get('ref:IL:inature') and details:return 'attraction'
    if amenity in {'parking','toilets'}:return amenity
    if amenity=='place_of_worship':return 'historic'
    if any(tags.get(k) and tags.get(k) not in {'no','false'} for k in ('amenity','shop','office','healthcare','emergency','craft','tourism')):return 'osm_other'
    if details and natural and natural not in {'water','wood','scrub','grassland','sand','valley','ridge','cliff','peak'}:return 'osm_other'
    return ''


def render_properties(tags, memberships, osm_key):
    p = trail_class(tags, memberships)
    kind = next((tags[k] for k in ('highway', 'railway', 'aeroway', 'place', 'waterway', 'landuse', 'natural', 'leisure') if tags.get(k)), '')
    if tags.get('boundary') == 'protected_area' or tags.get('leisure') == 'nature_reserve':
        kind = 'reserve'
    if tags.get('landuse') == 'military' or tags.get('military'):
        kind = 'military'
    if tags.get('power') in {'line','minor_line','tower','pole'}:
        kind = 'power_' + tags['power']
    cat = category(tags)
    group = 'water' if cat in {'spring','well','cistern','waterhole','waterfall','water_body','swimming','fountain','drinking_water'} else 'camp' if cat in {'camp_site','caravan_site','picnic_site','shelter'} else 'utility' if cat in {'parking','toilets','information','fuel'} else 'attraction' if cat else ''
    p.update({'bd_kind': kind, 'bd_category': category(tags),
              'bd_name': tags.get('name:he') or tags.get('name') or tags.get('name:en') or '',
              'bd_name_he': tags.get('name:he', ''), 'bd_name_en': tags.get('name:en', ''),
              'bd_rail': bool(tags.get('railway')), 'bd_link': str(tags.get('highway', '')).endswith('_link'),
              'bd_poi_icon': poi_icon(tags, osm_key)})
    p['bd_poi_group'] = group
    p['bd_photo_reference'] = any(v and (k.startswith('image') or k.startswith('wikimedia_commons')) for k,v in tags.items())
    p['bd_wikipedia_article'] = any(v and k.startswith('wikipedia') for k,v in tags.items())
    p['bd_rank'] = (0 if p['bd_photo_reference'] or p['bd_wikipedia_article'] else 10) + (0 if p['bd_name'] else 20) + (5 if group=='utility' else 0)
    p['bd_icon_category'] = 'nature_reserve' if kind=='reserve' else tags.get('natural') if tags.get('natural') in {'tree','flowers'} else cat
    if cat=='information' and tags.get('information'):
        p['bd_icon_category'] = {'guidepost':'guidepost','board':'information-board','map':'information-map','office':'information-office','visitor_centre':'information-visitor-centre'}.get(tags['information'],'information')
    try:
        p['bd_elevation'] = float(tags.get('ele','0').replace(',','.'))
    except ValueError:
        p['bd_elevation'] = 0
    try:
        p['bd_admin_level'] = int(tags.get('admin_level', '0'))
    except ValueError:
        p['bd_admin_level'] = 0
    try:
        p['bd_layer'] = max(-10, min(10, int(tags.get('layer', '0'))))
    except ValueError:
        p['bd_layer'] = 0
    approved = []
    for membership in memberships:
        entry = verified_route(membership)
        if entry:
            approved.append(entry)
    approved.sort(key=lambda x: x['relation_id'])
    for slot, entry in enumerate(approved):
        key = entry['icon_id']
        p['bd_' + key] = True
        p['bd_slot_' + key] = slot
    p['bd_route_ids'] = ';'.join(str(e['relation_id']) for e in approved)
    return p
