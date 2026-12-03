"""Fetch one regional PBF, verify upstream checksum; never scrape public tiles."""
import argparse
from datetime import datetime, timezone, timedelta
from pathlib import Path
import re
import urllib.request
import osmium
from common import SOURCE_URL, UA, MAX_SOURCE, atomic_json, digest


def get(url, limit):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA}), timeout=60) as response:
        if not response.url.startswith('https://download.geofabrik.de/'):
            raise ValueError('Unexpected upstream redirect')
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError('Upstream metadata too large')
        return raw


def remote_checksum():
    text = get(SOURCE_URL + '.md5', 1024).decode('ascii').strip()
    if not re.fullmatch(r'[a-fA-F0-9]{32}\s+\*?israel-and-palestine-latest.osm.pbf', text):
        raise ValueError('Unexpected Geofabrik checksum format')
    return text[:32].lower()


def inspect(path, max_age_days=7):
    with osmium.io.Reader(str(path)) as reader:
        h = reader.header()
        stamp = h.get('osmosis_replication_timestamp')
    if not stamp:
        raise ValueError('PBF replication timestamp missing')
    instant = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    now = datetime.now(timezone.utc)
    if instant.tzinfo is None or instant > now + timedelta(hours=1) or now - instant > timedelta(days=max_age_days):
        raise ValueError('PBF snapshot stale or future dated')
    if not 0 < Path(path).stat().st_size <= MAX_SOURCE:
        raise ValueError('PBF exceeds configured source size budget')
    return {'url': SOURCE_URL, 'osmTimestamp': stamp, 'sha256': digest(path),
            'md5': digest(path, 'md5'), 'bytes': Path(path).stat().st_size,
            'license': 'ODbL-1.0', 'attribution': '© OpenStreetMap contributors'}


def fetch(target):
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    expected = remote_checksum()
    if target.is_file() and digest(target, 'md5') == expected:
        return inspect(target)
    part = target.with_name(target.name + '.part')
    part.unlink(missing_ok=True)
    try:
        request = urllib.request.Request(SOURCE_URL, headers={'User-Agent': UA})
        with urllib.request.urlopen(request, timeout=90) as response, part.open('wb') as output:
            if not response.url.startswith('https://download.geofabrik.de/'):
                raise ValueError('Unexpected source redirect')
            total = 0
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_SOURCE:
                    raise ValueError('Source byte budget reached')
                output.write(chunk)
        if digest(part, 'md5') != expected:
            raise ValueError('Upstream changed during download or checksum failed; retry next run')
        metadata = inspect(part)
        part.replace(target)
        return metadata
    finally:
        part.unlink(missing_ok=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    atomic_json(a.output.with_suffix('.source.json'), fetch(a.output))
