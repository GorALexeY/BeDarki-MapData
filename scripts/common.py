"""Shared integrity and resource guards. No cloud credentials or paid APIs."""
from pathlib import Path
import hashlib
import json
import os
import time

VERSION = '0.1.5'
SCHEMA = 'bedarki-mapdata-v1'
SOURCE_URL = 'https://download.openstreetmap.fr/extracts/asia/israel_and_palestine.osm.pbf'
UA = 'BeDarki-MapData/0.1 (+https://bedarki.app)'
MAX_SOURCE = 256 * 1024 * 1024
MAX_RELEASE_ASSET = 1900 * 1024 * 1024
MAX_RELEASE_TOTAL = 3500 * 1024 * 1024


def digest(path, algorithm='sha256'):
    h = hashlib.new(algorithm)
    with Path(path).open('rb') as stream:
        while chunk := stream.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def compact(data):
    return json.dumps(data, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


def atomic_json(path, data):
    path = Path(path)
    tmp = path.with_name(path.name + '.part')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    os.replace(tmp, path)


class Budget:
    def __init__(self, seconds=7200, min_free_bytes=1024**3):
        self.deadline = time.monotonic() + seconds
        self.min_free = min_free_bytes

    def check(self, directory):
        import shutil
        if time.monotonic() > self.deadline:
            raise RuntimeError('Build time budget reached; nothing may be published')
        if shutil.disk_usage(directory).free < self.min_free:
            raise RuntimeError('Disk reserve reached; nothing may be published')
