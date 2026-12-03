"""Publish verified candidate assets as one GitHub release, no billable storage.

Only the explicit --publish switch writes to GitHub. A failed draft does not
replace the previous published release. No release is deleted automatically.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
from build import verify_assets
from common import SCHEMA, atomic_json


def gh(*args):
    result = subprocess.run(['gh', *args], text=True, capture_output=True)
    if result.returncode:
        raise subprocess.CalledProcessError(result.returncode, ['gh', *args], result.stdout, result.stderr)
    return result.stdout.strip()


def validate_repository(name):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]*/BeDarki-MapData', name):
        raise ValueError('Expected OWNER/BeDarki-MapData repository')
    metadata = json.loads(gh('api', 'repos/' + name))
    if metadata.get('private') is not False or metadata.get('archived'):
        raise ValueError('Only an active PUBLIC repository is allowed by the free policy')
    return metadata


def find_draft(repository, tag):
    # The tag endpoint addresses published releases. Drafts are listed only
    # for the authenticated repository writer, then accessed by numeric ID.
    matches = []
    for page in range(1, 11):
        entries = json.loads(gh('api', f'repos/{repository}/releases?per_page=100&page={page}'))
        if not isinstance(entries, list):
            raise ValueError('Unexpected releases response')
        matches.extend(entry for entry in entries if entry.get('tag_name') == tag and entry.get('draft') is True)
        if len(entries) < 100:
            break
    else:
        raise ValueError('Release listing budget exceeded')
    if len(matches) != 1:
        raise ValueError('Expected exactly one draft for this map snapshot')
    ident = matches[0].get('id')
    if not isinstance(ident, int) or isinstance(ident, bool) or ident <= 0:
        raise ValueError('Invalid draft release ID')
    return json.loads(gh('api', f'repos/{repository}/releases/{ident}'))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--directory', type=Path, default=Path('dist'))
    p.add_argument('--repository', required=True)
    p.add_argument('--publish', action='store_true')
    a = p.parse_args()
    manifest = json.loads((a.directory / 'manifest.json').read_text())
    if manifest.get('schema') != SCHEMA or manifest.get('productionReady') is not False:
        raise ValueError('Only candidate mapdata-v1 releases supported')
    tag = manifest['release']
    if not re.fullmatch(r'osm-[0-9TZ]+-[0-9a-f]{10}-[0-9a-f]{10}', tag):
        raise ValueError('Unexpected release tag')
    validate_repository(a.repository)
    verify_assets(a.directory, manifest)
    for item in manifest['assets']:
        item['url'] = f'https://github.com/{a.repository}/releases/download/{tag}/{item["name"]}'
    atomic_json(a.directory / 'manifest.json', manifest)
    print(json.dumps({'repository': a.repository, 'release': tag, 'candidate': True,
                      'publishRequested': a.publish, 'assetCount': len(manifest['assets']) + 1}))
    if not a.publish:
        return
    # Do not overwrite an existing published release. Editing immutable map
    # snapshots while phones use them could mix geometries and metadata.
    try:
        existing = json.loads(gh('api', f'repos/{a.repository}/releases/tags/{tag}'))
    except subprocess.CalledProcessError as error:
        if 'HTTP 404' not in (error.stderr or ''):
            raise
        existing = None
    if existing is not None:
        raise ValueError('Release tag already exists; inspect it before retrying')
    note = a.directory / 'RELEASE-NOTES.txt'
    note.write_text('BeDarki MapData candidate\n\nOSM snapshot: ' + manifest['source']['osmTimestamp']
                    + '\nData: © OpenStreetMap contributors, ODbL 1.0.\n'
                    + 'Complete regional OSM source included.\n'
                    + 'Not connected to Android: adapter and visual parity checks pending.\n', encoding='utf-8')
    gh('release', 'create', tag, '--repo', a.repository, '--draft', '--title', tag, '--notes-file', str(note))
    assets = [str(a.directory / x['name']) for x in manifest['assets']] + [str(a.directory / 'manifest.json')]
    gh('release', 'upload', tag, *assets, '--repo', a.repository)
    # Confirm server-side asset sizes, then atomically expose the complete set.
    release = find_draft(a.repository, tag)
    if release.get('tag_name') != tag or release.get('draft') is not True:
        raise ValueError('Draft changed before verification')
    actual = {x['name']: x for x in release['assets']}
    expected = {Path(path).name: Path(path).stat().st_size for path in assets}
    if set(actual) != set(expected) or any(actual[name]['size'] != size for name, size in expected.items()):
        raise ValueError('Draft asset verification failed; previous release remains current')
    # GitHub exposes SHA-256 digests on uploaded release assets. Verify where
    # provided; downloaded range and full checksum validation is a separate gate.
    for item in manifest['assets']:
        remote_digest = actual[item['name']].get('digest')
        if remote_digest and remote_digest != 'sha256:' + item['sha256']:
            raise ValueError('Uploaded release asset digest mismatch')
    gh('release', 'edit', tag, '--repo', a.repository, '--draft=false', '--latest')
    print('PUBLISHED ' + release['html_url'])


if __name__ == '__main__':
    main()
