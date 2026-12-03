"""Build a candidate release locally; never deploy or change Android styles."""
import argparse
import gzip
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time
from common import VERSION, SCHEMA, Budget, MAX_RELEASE_ASSET, MAX_RELEASE_TOTAL, atomic_json, digest
from collect import collect
from fetch import fetch, inspect
from mobile_assets import export_mobile_assets


def builder_digest(root):
    import hashlib
    h = hashlib.sha256()
    paths = [*root.glob('scripts/*.py'), *root.glob('config/*.json'), *root.glob('config/*.geojson'), root / 'requirements.txt', root / 'toolchain.json']
    for path in sorted(paths):
        h.update(str(path.relative_to(root)).encode())
        h.update(path.read_bytes())
    return h.hexdigest()


def verify_assets(directory, manifest):
    total = 0
    for item in manifest['assets']:
        path = directory / item['name']
        if path.name != item['name'] or not path.is_file():
            raise ValueError('Unsafe or missing release asset')
        if path.stat().st_size != item['bytes'] or digest(path) != item['sha256']:
            raise ValueError('Release asset integrity mismatch: ' + item['name'])
        if item['bytes'] > MAX_RELEASE_ASSET:
            raise ValueError('Release asset exceeds budget')
        total += item['bytes']
    if total > MAX_RELEASE_TOTAL:
        raise ValueError('Total release budget exceeded')


def tile(collection, target, executable, seconds=3600):
    paths = sorted(collection.glob('*.geojsonseq'))
    # No feature coalescing, merging, dropping or shared geometry heuristics.
    # Original OSM way membership is attached before this spatial clipping.
    cmd = [str(executable), '--force', '--quiet', '--output', str(target),
           '--minimum-zoom=0', '--maximum-zoom=14', '--no-feature-limit',
           '--no-tile-size-limit', '--no-tiny-polygon-reduction', '--drop-rate=1',
           '--buffer=8', '--name=BeDarki OSM Data',
           '--attribution=© OpenStreetMap contributors',
           *[str(p) for p in paths if p.stat().st_size]]
    env = dict(os.environ, TIPPECANOE_MAX_THREADS='2')
    cmd.insert(1, '--temporary-directory=' + str(target.parent.resolve()))
    process = subprocess.Popen(cmd, env=env, start_new_session=True)
    reserve = Budget(seconds=seconds)
    try:
        while process.poll() is None:
            reserve.check(target.parent)
            time.sleep(2)
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode, cmd)
    except BaseException:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, default=Path('build'))
    parser.add_argument('--output', type=Path, default=Path('dist'))
    parser.add_argument('--pbf', type=Path)
    parser.add_argument('--tippecanoe', default='tippecanoe')
    parser.add_argument('--reuse-collection', action='store_true', help='Only reuse a matching source + builder fingerprint')
    args = parser.parse_args()
    start = time.monotonic()
    budget = Budget()
    root = Path(__file__).resolve().parents[1]
    args.work.mkdir(parents=True, exist_ok=True)
    args.output.mkdir(parents=True, exist_ok=True)
    candidate = args.output / 'manifest.json'
    candidate.unlink(missing_ok=True)
    pbf = args.pbf or args.work / 'israel.osm.pbf'
    source = inspect(pbf) if args.pbf else fetch(pbf)
    fingerprint = {'sourceSha256': source['sha256'], 'builderSha256': builder_digest(root)}
    collection = args.work / 'collection'
    old = collection / 'fingerprint.json'
    if not (args.reuse_collection and old.is_file() and json.loads(old.read_text()) == fingerprint
            and (collection / 'objects.sqlite').is_file() and (collection / 'collection-report.json').is_file()):
        if collection.exists():
            shutil.rmtree(collection)
        report = collect(pbf, collection, source, budget)
        atomic_json(old, fingerprint)
    else:
        report = json.loads((collection / 'collection-report.json').read_text())
    budget.check(args.work)
    tile_path = args.output / 'israel.pmtiles.part'
    tile_path.unlink(missing_ok=True)
    # Tippecanoe chooses file type by extension; use a staging directory with
    # the correct .pmtiles suffix, then atomically publish its completed file.
    staging = args.work / 'tiles'
    staging.mkdir(exist_ok=True)
    stage_map = staging / 'israel.pmtiles'
    tile(collection, stage_map, args.tippecanoe)
    shutil.copyfile(stage_map, tile_path)
    tile_path.replace(args.output / 'israel.pmtiles')
    budget.check(args.work)
    index = args.output / 'objects.sqlite.gz'
    with (collection / 'objects.sqlite').open('rb') as src, index.open('wb') as raw:
        with gzip.GzipFile(fileobj=raw, mode='wb', filename='', mtime=0, compresslevel=6) as dst:
            shutil.copyfileobj(src, dst)
    shutil.copyfile(pbf, args.output / 'israel.osm.pbf')
    mobile_assets = export_mobile_assets(collection / 'objects.sqlite', pbf, args.output, source)
    atomic_json(args.output / 'collection-report.json', report)
    release = 'osm-' + source['osmTimestamp'].replace(':', '').replace('-', '') + '-' + source['sha256'][:10] + '-' + fingerprint['builderSha256'][:10]
    manifest = {'schema': SCHEMA, 'builderVersion': VERSION, 'release': release,
                'source': source, 'builderSha256': fingerprint['builderSha256'],
                'productionReady': False,
                'requiresAppAdapter': True,
                'roadGeometryPolicy': 'one OSM way; markings in the same feature; no parallel external road source',
                'externalUnchanged': ['terrain/DEM', 'contours derived on device', 'BRouter routing graph', 'weather/IMS radar', 'photo origins'],
                'staticApkPolicy': 'retain current small static assets and themes; not part of this OSM publication',
                'layers': report['layers'], 'renderLayers': report['renderLayers'],
                'renderPolicy': 'country-clipped-visible-geometry-v1', 'maxzoom': 14, 'assets': []}
    for name, role in [('israel.pmtiles', 'vector-map'), ('objects.sqlite.gz', 'details-search-index'),
                       ('israel.osm.pbf', 'complete-ODbL-source'), ('collection-report.json', 'audit'), *mobile_assets]:
        path = args.output / name
        manifest['assets'].append({'name': name, 'role': role, 'bytes': path.stat().st_size, 'sha256': digest(path)})
    manifest['presentationSchema'] = 'bedarki-presentation-v1'
    manifest['searchSchema'] = 'bedarki-search-v1'
    manifest['trailSchema'] = 'bedarki-trail-v1'
    verify_assets(args.output, manifest)
    manifest['buildSeconds'] = round(time.monotonic() - start, 2)
    atomic_json(candidate, manifest)
    print(json.dumps({'release': release, 'assets': manifest['assets'], 'seconds': manifest['buildSeconds']}), flush=True)


if __name__ == '__main__':
    main()
