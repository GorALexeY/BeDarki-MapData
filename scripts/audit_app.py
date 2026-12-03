"""Account for every current template source before an Android adapter is allowed."""
import argparse
import hashlib
import json
from pathlib import Path
from common import atomic_json

ASSIGNMENTS = {
    'baderekh-osm': ('cloud', 'all OSM base tags/geometry in regional PBF, index and new vector schema'),
    'baderekh-dem': ('external', 'Mapterhorn DEM remains separate and cached; not an OSM object'),
    'baderekh-contours': ('device', 'derived from the cached DEM by the existing engine'),
    'baderekh-peaks': ('cloud', 'OSM natural=peak/volcano, original ele tag; APK fallback retained until adapter'),
    'baderekh-overlays': ('cloud', 'OSM polygons and tags; official non-OSM boundaries remain separate'),
    'baderekh-overlay-labels': ('device', 'label anchors derived from the corresponding polygons'),
    'baderekh-routes': ('cloud', 'same road-way geometry plus original route relation attributes'),
    'baderekh-pois': ('cloud', 'all raw OSM POI tags/media links; current category adapter still required'),
    'baderekh-osm-fuel': ('cloud', 'amenity=fuel from OSM only'),
    'baderekh-map-details': ('cloud', 'OSM raw categorical tags and original polygon geometry'),
    'baderekh-aeroways': ('cloud', 'OSM aeroway objects'),
    'baderekh-landforms': ('cloud', 'OSM natural, power, man_made and other original tags'),
    'baderekh-coverage': ('apk', 'small static coverage boundary'),
    'baderekh-outside-mask': ('apk', 'small static display mask'),
    'baderekh-passability': ('device', 'existing conservative classifier reads the same road feature; no late separate overlay')
}


def audit(project):
    assets = project / 'app/src/main/assets'
    result = {'appVersion': '0.6.17', 'themes': {}, 'productionReady': False,
              'runtimeAndNonOsm': {
                  'officialBoundariesTravelAreas': 'retain APK data; refresh separately when justified',
                  'geoContextAndWaterContext': 'retain APK safety/context reference data during this stage',
                  'routing': 'BRouter RD5 graph and application profiles remain separate; PBF tiles are not a route graph',
                  'weatherRadar': 'existing weather/IMS services, not mirrored into OSM package',
                  'photos': 'preserve OSM media links; download images from the original service with current cache',
                  'iconsFontsThemes': 'APK resources, unchanged',
                  'cellSites': 'retain current separate source; never fabricate tower locations from OSM completeness'}}
    for theme in ('day', 'night', 'twilight'):
        path = assets / (theme + '.json')
        style = json.loads(path.read_text())
        if set(style['sources']) != set(ASSIGNMENTS):
            raise ValueError('Map sources changed; update migration inventory first')
        result['themes'][theme] = {'layerCount': len(style['layers']), 'styleSha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                'sources': {key: {'placement': ASSIGNMENTS[key][0], 'reason': ASSIGNMENTS[key][1],
                            'layerIds': [x['id'] for x in style['layers'] if x.get('source') == key]} for key in style['sources']}}
    result['status'] = 'source inventory complete; field/category/visual parity is a separate required gate'
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--app-project', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    atomic_json(a.output, audit(a.app_project))
