import errno
import http.client
import io
from pathlib import Path
import socket
import ssl
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import urllib.error
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import fetch


class Response(io.BytesIO):
    url = fetch.SOURCE_URL


class NetworkTests(unittest.TestCase):
    def test_configured_source_is_allowed(self):
        fetch._check_origin(fetch.SOURCE_URL)
        self.assertIn('download.openstreetmap.fr/', fetch.SOURCE_URL)

    def test_checksum_filename_tracks_configured_source(self):
        with patch.object(fetch, 'get', return_value=b'0123456789abcdef0123456789abcdef  israel_and_palestine.osm.pbf'):
            self.assertEqual(fetch.remote_checksum(), '0123456789abcdef0123456789abcdef')

    def test_wrong_checksum_filename_is_rejected(self):
        with patch.object(fetch, 'get', return_value=b'0123456789abcdef0123456789abcdef  wrong-region.osm.pbf'):
            with self.assertRaises(ValueError):
                fetch.remote_checksum()

    def test_network_error_switches_to_ipv4(self):
        failure=urllib.error.URLError(OSError(errno.ENETUNREACH,'Network is unreachable'))
        with patch.object(fetch,'_open',side_effect=[failure,failure,Response(b'ok')]) as op, patch.object(fetch.time,'sleep'):
            self.assertEqual(fetch.get(fetch.SOURCE_URL+'.md5',1024),b'ok')
        self.assertEqual([c.kwargs['ipv4'] for c in op.call_args_list],[False,False,True])

    def test_retry_budget_and_honest_final_error(self):
        failure=urllib.error.URLError(OSError(errno.ENETUNREACH,'Network is unreachable'))
        with patch.object(fetch,'_open',side_effect=failure) as op, patch.object(fetch.time,'sleep'):
            with self.assertRaisesRegex(RuntimeError,'OSM source remains unreachable'):
                fetch.get(fetch.SOURCE_URL+'.md5',1024)
        self.assertEqual(op.call_count,4)

    def test_does_not_retry_denial_or_cert_error(self):
        errors=[urllib.error.HTTPError(fetch.SOURCE_URL,403,'Forbidden',{},None),
                urllib.error.HTTPError(fetch.SOURCE_URL,429,'Too Many Requests',{},None),
                urllib.error.URLError(ssl.SSLCertVerificationError(1,'bad cert'))]
        for error in errors:
            with self.subTest(error=str(error)), patch.object(fetch,'_open',side_effect=error) as op, patch.object(fetch.time,'sleep'):
                with self.assertRaises(type(error)):
                    fetch.get(fetch.SOURCE_URL+'.md5',1024)
                self.assertEqual(op.call_count,1)

    def test_metadata_limit(self):
        with patch.object(fetch,'_open',return_value=Response(b'x'*1025)):
            with self.assertRaisesRegex(ValueError,'metadata too large'):
                fetch.get(fetch.SOURCE_URL+'.md5',1024)

    def test_partial_download_restarts_from_zero(self):
        class Broken(Response):
            def __init__(self):super().__init__(b'partial');self.called=False
            def read(self,size):
                if self.called:raise ConnectionResetError(errno.ECONNRESET,'reset')
                self.called=True;return super().read(size)
        with tempfile.TemporaryDirectory() as d, patch.object(fetch,'_open',side_effect=[Broken(),Response(b'complete')]), patch.object(fetch.time,'sleep'):
            path=Path(d)/'file.part'
            fetch._transfer(fetch.SOURCE_URL,1024,path)
            self.assertEqual(path.read_bytes(),b'complete')

    def test_byte_limit(self):
        with tempfile.TemporaryDirectory() as d, patch.object(fetch,'_open',return_value=Response(b'123456')):
            with self.assertRaisesRegex(ValueError,'byte budget'):
                fetch._transfer(fetch.SOURCE_URL,5,Path(d)/'file.part')

    def test_origin_and_tls_downgrade_rejected(self):
        for url in ['http://download.geofabrik.de/file','https://download.geofabrik.de.evil.test/file','https://example.org/file','https://user@download.geofabrik.de/file']:
            with self.subTest(url=url),self.assertRaises(ValueError):fetch._check_origin(url)

    def test_ipv4_only_socket_selection_and_retry_close(self):
        first=Mock();first.connect.side_effect=OSError(errno.ECONNREFUSED,'refused');second=Mock()
        rows=[(socket.AF_INET,socket.SOCK_STREAM,6,'',('192.0.2.1',443)),(socket.AF_INET,socket.SOCK_STREAM,6,'',('192.0.2.2',443))]
        with patch.object(fetch.socket,'getaddrinfo',return_value=rows) as lookup,patch.object(fetch.socket,'socket',side_effect=[first,second]):
            self.assertIs(fetch._ipv4_connect(('download.geofabrik.de',443),10),second)
            self.assertEqual(lookup.call_args.args[2],socket.AF_INET)
            first.close.assert_called_once()
            second.settimeout.assert_called_once_with(10)

    def test_https_still_checks_certificates(self):
        conn=fetch._IPv4HTTPSConnection('download.geofabrik.de')
        self.assertTrue(conn._context.check_hostname)
        self.assertEqual(conn._context.verify_mode,ssl.CERT_REQUIRED)
        self.assertIs(conn._create_connection,fetch._ipv4_connect)
        conn.close()

    def test_failed_transfer_keeps_existing_source(self):
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/'israel.osm.pbf';target.write_bytes(b'previous valid source')
            with patch.object(fetch,'remote_checksum',return_value='new checksum'),patch.object(fetch,'_transfer',side_effect=RuntimeError('network')):
                with self.assertRaises(RuntimeError):fetch.fetch(target)
            self.assertEqual(target.read_bytes(),b'previous valid source')
            self.assertFalse(target.with_name(target.name+'.part').exists())

    def test_checksum_failure_not_published(self):
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/'israel.osm.pbf';target.write_bytes(b'previous valid source')
            def fake_transfer(url,limit,path):path.write_bytes(b'wrong download')
            with patch.object(fetch,'remote_checksum',return_value='0'*32),patch.object(fetch,'_transfer',side_effect=fake_transfer):
                with self.assertRaisesRegex(ValueError,'checksum failed'):fetch.fetch(target)
            self.assertEqual(target.read_bytes(),b'previous valid source')
            self.assertFalse(target.with_name(target.name+'.part').exists())


if __name__=='__main__':unittest.main()
