import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import yaml
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from build import verify_assets, builder_digest
from common import Budget, SCHEMA, digest
import publish


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        p = self.root / 'data.bin'
        p.write_bytes(b'original')
        self.manifest = {'schema': SCHEMA, 'productionReady': False,
                         'release': 'osm-20261201T000000Z-1234567890-abcdef1234',
                         'source': {'osmTimestamp': '2026-12-01T00:00:00Z'},
                         'assets': [{'name': p.name, 'bytes': p.stat().st_size, 'sha256': digest(p)}]}
        (self.root / 'manifest.json').write_text(json.dumps(self.manifest))

    def tearDown(self):
        self.temp.cleanup()

    def test_corrupt_same_size_rejected(self):
        (self.root / 'data.bin').write_bytes(b'changed!')
        with self.assertRaises(ValueError):
            verify_assets(self.root, self.manifest)

    def test_partial_download_rejected(self):
        (self.root / 'data.bin').write_bytes(b'orig')
        with self.assertRaises(ValueError):
            verify_assets(self.root, self.manifest)

    def test_traversal_rejected(self):
        self.manifest['assets'][0]['name'] = '../data.bin'
        with self.assertRaises(ValueError):
            verify_assets(self.root, self.manifest)

    def test_private_repo_rejected(self):
        with patch.object(publish, 'gh', return_value='{"private":true}'):
            with self.assertRaises(ValueError):
                publish.validate_repository('owner/BeDarki-MapData')

    def test_wrong_repository_rejected(self):
        with self.assertRaises(ValueError):
            publish.validate_repository('owner/AndroidPrivateApp')

    def test_no_publish_switch_causes_no_write(self):
        with patch.object(publish, 'gh', return_value='{"private":false}') as call:
            with patch.object(sys, 'argv', ['publish.py', '--directory', str(self.root), '--repository', 'owner/BeDarki-MapData']):
                publish.main()
            self.assertEqual(call.call_count, 1)
            self.assertEqual(call.call_args.args, ('api', 'repos/owner/BeDarki-MapData'))

    def test_upload_failure_never_exposes_draft(self):
        calls = []
        def fake(*args):
            calls.append(args)
            if args == ('api', 'repos/owner/BeDarki-MapData'):
                return '{"private":false}'
            if args[:2] == ('api', 'repos/owner/BeDarki-MapData/releases/tags/' + self.manifest['release']):
                import subprocess
                raise subprocess.CalledProcessError(1, ['gh'], stderr='HTTP 404')
            if args[:2] == ('release', 'upload'):
                raise RuntimeError('upload failed')
            return ''
        with patch.object(publish, 'gh', side_effect=fake):
            with patch.object(sys, 'argv', ['publish.py', '--directory', str(self.root), '--repository', 'owner/BeDarki-MapData', '--publish']):
                with self.assertRaises(RuntimeError):
                    publish.main()
        self.assertTrue(any(c[:2] == ('release', 'create') and '--draft' in c for c in calls))
        self.assertFalse(any(c[:2] == ('release', 'edit') for c in calls))

    def test_resource_guard_fails_closed(self):
        with self.assertRaises(RuntimeError):
            Budget(seconds=-1, min_free_bytes=0).check(self.root)
        with self.assertRaises(RuntimeError):
            Budget(min_free_bytes=10**20).check(self.root)

    def test_only_standard_public_runner_and_no_paid_storage(self):
        wf = yaml.safe_load((Path(__file__).resolve().parents[1] / '.github/workflows/mapdata.yml').read_text())
        job = wf['jobs']['build']
        self.assertEqual(job['runs-on'], 'ubuntu-24.04')
        self.assertIn('github.event.repository.private == false', job['if'])
        for step in job['steps']:
            self.assertNotIn('upload-artifact', step.get('uses', ''))
            self.assertNotIn('actions/cache', step.get('uses', ''))
            self.assertNotIn('wrangler', step.get('run', ''))

    def test_builder_profile_change_forces_rebuild(self):
        (self.root / 'scripts').mkdir()
        (self.root / 'scripts/x.py').write_text('value=1')
        (self.root / 'requirements.txt').write_text('a==1')
        (self.root / 'toolchain.json').write_text('{}')
        before = builder_digest(self.root)
        (self.root / 'scripts/x.py').write_text('value=2')
        self.assertNotEqual(before, builder_digest(self.root))


if __name__ == '__main__':
    unittest.main()
