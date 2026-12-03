"""Compare upstream checksum AND builder fingerprint before doing heavy work."""
import json
import os
from pathlib import Path
import re
import subprocess
from build import builder_digest
from fetch import remote_checksum
from common import SCHEMA


def main():
    repo = os.environ['GITHUB_REPOSITORY']
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]*/BeDarki-MapData', repo):
        raise ValueError('Unexpected repository')
    expected = remote_checksum()
    fingerprint = builder_digest(Path(__file__).resolve().parents[1])
    # A missing release is normal for a new repository. Authentication, quota
    # or server errors must not trigger a destructive/fake first publication.
    result = subprocess.run(['gh', 'api', f'repos/{repo}/releases/latest'], text=True, capture_output=True)
    if result.returncode:
        if 'HTTP 404' not in result.stderr:
            raise RuntimeError(result.stderr)
        changed = True
    else:
        release = json.loads(result.stdout)
        if release.get('draft'):
            raise ValueError('Latest publication is a draft')
        asset = next(x for x in release['assets'] if x['name'] == 'manifest.json')
        # Use gh authenticated asset endpoint; no arbitrary URL from an external
        # manifest is executed or used as a credential-bearing download target.
        manifest = json.loads(subprocess.check_output(['gh', 'api', f'repos/{repo}/releases/assets/{asset["id"]}',
                               '-H', 'Accept: application/octet-stream'], text=True))
        if manifest.get('schema') != SCHEMA:
            raise ValueError('Unsupported published manifest')
        changed = not (manifest['source']['md5'] == expected and manifest['builderSha256'] == fingerprint)
    with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
        output.write('changed=' + str(changed).lower() + '\n')
    print('Source or builder changed' if changed else 'Current snapshot and builder already published')


if __name__ == '__main__':
    main()
