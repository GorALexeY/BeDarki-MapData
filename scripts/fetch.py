"""Fetch one regional PBF, verify upstream checksum; never scrape public tiles."""
import argparse
from datetime import datetime, timezone, timedelta
from pathlib import Path
import re
import errno
import http.client
import socket
import ssl
import time
import urllib.error
from urllib.parse import urlsplit
import urllib.request
import osmium
from common import SOURCE_URL, UA, MAX_SOURCE, atomic_json, digest


def _check_origin(url):
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or parsed.hostname != urlsplit(SOURCE_URL).hostname
            or parsed.port not in (None, 443) or parsed.username or parsed.password):
        raise ValueError('Unexpected upstream origin')


def _ipv4_connect(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    last = None
    for family, socktype, proto, _, destination in socket.getaddrinfo(
            address[0], address[1], socket.AF_INET, socket.SOCK_STREAM):
        connection = socket.socket(family, socktype, proto)
        try:
            if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                connection.settimeout(timeout)
            if source_address:
                connection.bind(source_address)
            connection.connect(destination)
            return connection
        except OSError as error:
            connection.close()
            last = error
    if last is not None:
        raise last
    raise OSError('No IPv4 address available for upstream connection')


class _IPv4HTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # HTTPSConnection retains normal TLS/SNI and certificate verification.
        self._create_connection = _ipv4_connect


class _IPv4HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, request):
        return self.do_open(_IPv4HTTPSConnection, request, context=self._context)


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        _check_origin(newurl)
        return super().redirect_request(request, fp, code, message, headers, newurl)


def _open(url, ipv4=False):
    _check_origin(url)
    handlers = [_SafeRedirect()]
    if ipv4:
        handlers.append(_IPv4HTTPSHandler())
    opener = urllib.request.build_opener(*handlers)
    return opener.open(urllib.request.Request(url, headers={'User-Agent': UA}), timeout=30)


def _retryable(error):
    if isinstance(error, urllib.error.HTTPError):
        return error.code in (500, 502, 503, 504)
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    if isinstance(reason, ssl.SSLError):
        return False
    return (isinstance(reason, (TimeoutError, http.client.IncompleteRead,
                               http.client.RemoteDisconnected))
            or isinstance(reason, OSError) and reason.errno in (
                errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ECONNRESET,
                errno.ECONNREFUSED, errno.ETIMEDOUT, errno.EPIPE, socket.EAI_AGAIN))


def _transfer(url, limit, target=None):
    # Retry the complete transfer, not just connection establishment. A partial
    # PBF is truncated on retry and can never replace an existing valid file.
    for attempt in range(4):
        ipv4 = attempt >= 2
        try:
            with _open(url, ipv4=ipv4) as response:
                _check_origin(response.url)
                if target is None:
                    raw = response.read(limit + 1)
                    if len(raw) > limit:
                        raise ValueError('Upstream metadata too large')
                    return raw
                with Path(target).open('wb') as output:
                    total = 0
                    while chunk := response.read(1024 * 1024):
                        total += len(chunk)
                        if total > limit:
                            raise ValueError('Source byte budget reached')
                        output.write(chunk)
                return None
        except (OSError, urllib.error.URLError, http.client.HTTPException) as error:
            if target is not None:
                Path(target).unlink(missing_ok=True)
            if not _retryable(error):
                raise
            mode = 'IPv4' if ipv4 else 'automatic'
            print(f'OSM source connection attempt {attempt + 1}/4 ({mode}) failed: {error}', flush=True)
            if attempt == 3:
                raise RuntimeError('OSM source remains unreachable after automatic and IPv4 attempts; '
                                   'publication stopped, previous map retained') from error
            time.sleep((1, 3, 5)[attempt])


def get(url, limit):
    return _transfer(url, limit)


def remote_checksum():
    text = get(SOURCE_URL + '.md5', 1024).decode('ascii').strip()
    filename = Path(urlsplit(SOURCE_URL).path).name
    if not re.fullmatch(r'[a-fA-F0-9]{32}\s+\*?' + re.escape(filename), text):
        raise ValueError('Unexpected OSM source checksum format')
    return text[:32].lower()


def inspect(path, max_age_days=7):
    # Download staging names end with .part; the payload is still OSM PBF.
    with osmium.io.Reader(osmium.io.File(str(path), 'pbf')) as reader:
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
        _transfer(SOURCE_URL, MAX_SOURCE, part)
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
