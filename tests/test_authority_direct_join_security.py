import asyncio
import hashlib
from pathlib import Path
import ssl
import tempfile
import unittest

from authority.direct_join_security import (
    PinChangedError, confirm_trusted_pin, derive_shared_key, load_trusted_pin, normalize_endpoint,
    probe_certificate,
)
from authority.experimental_tls_tunnel import create_server_context
from test_authority_tls_tunnel_integration import TEST_CERTIFICATE, TEST_PRIVATE_KEY


class DirectJoinSecurityTests(unittest.TestCase):
    def test_normalizes_endpoints_and_rejects_non_endpoints(self):
        for host, port, expected in (
            ('ExAmPlE.com.', '08000', ('example.com', 8000)),
            ('127.0.0.1', 42, ('127.0.0.1', 42)),
            ('[2001:0DB8::0001]', 6000, ('2001:db8::1', 6000)),
        ):
            self.assertEqual(normalize_endpoint(host, port), expected)
        for host, port in (
            ('https://example.com', 443), ('example.com:443', 443), ('999.0.0.1', 2),
            ('0x7f000001', 2), ('0.0.0.0', 2), ('224.0.0.1', 2),
            ('example.com', 65536), ('example.com', True),
        ):
            with self.subTest(host=host, port=port), self.assertRaises(ValueError):
                normalize_endpoint(host, port)

    def test_pin_record_and_explicit_replacement(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'trusted-hosts.sqlite3'
            first, second = '1' * 64, '2' * 64
            self.assertIsNone(load_trusted_pin(path, 'example.com', 24444))
            self.assertFalse(path.exists())
            confirm_trusted_pin(path, 'Example.com.', '24444', first, expected_previous=None)
            self.assertEqual(load_trusted_pin(path, 'example.com', 24444), first)
            self.assertIsNone(load_trusted_pin(path, 'example.com', 24445))
            with self.assertRaises(PinChangedError):
                confirm_trusted_pin(path, 'example.com', 24444, second, expected_previous=None)
            self.assertEqual(load_trusted_pin(path, 'example.com', 24444), first)
            confirm_trusted_pin(path, 'example.com', 24444, second, expected_previous=first)
            with self.assertRaises(PinChangedError):
                confirm_trusted_pin(path, 'example.com', 24444, first, expected_previous=first)
            self.assertEqual(load_trusted_pin(path, 'example.com', 24444), second)

    def test_password_derivation_vectors_and_explicit_public_mode(self):
        fingerprint = 'e' * 64
        self.assertEqual(derive_shared_key('Example password', fingerprint).hex(),
                         'be75b9cae5ada8cf7ed7448d2ac5ec9bc71375f56d0bfa223c80327eebcc4044')
        self.assertEqual(derive_shared_key(None, fingerprint, open_server=True).hex(),
                         '370b0d304e26482972af1f2bd856a1caace4eeeae08fb96a27e1b5b08f09de58')
        self.assertNotEqual(derive_shared_key('Example password', 'f' * 64),
                            derive_shared_key('Example password', fingerprint))
        self.assertEqual(len(derive_shared_key('é' * 64, fingerprint)), 32)
        with self.assertRaisesRegex(ValueError, 'UTF-8'):
            derive_shared_key('é' * 65, fingerprint)
        with self.assertRaisesRegex(ValueError, 'required'):
            derive_shared_key(None, fingerprint)
        with self.assertRaisesRegex(ValueError, 'required'):
            derive_shared_key('', fingerprint)
        with self.assertRaisesRegex(ValueError, 'cannot use'):
            derive_shared_key('Example password', fingerprint, open_server=True)


class CertificateProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_probe_closes_without_sending_any_application_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            certificate, key = root / 'cert.pem', root / 'key.pem'
            certificate.write_text(TEST_CERTIFICATE, encoding='ascii')
            key.write_text(TEST_PRIVATE_KEY, encoding='ascii')
            observed = asyncio.Queue()

            async def accept(reader, writer):
                try:
                    observed.put_nowait(await reader.read())
                finally:
                    writer.close()
                    await writer.wait_closed()

            async with await asyncio.start_server(accept, '127.0.0.1', 0,
                                                   ssl=create_server_context(certificate, key)) as server:
                host, port = server.sockets[0].getsockname()
                fingerprint = await probe_certificate(host, port)
                expected = hashlib.sha256(ssl.PEM_cert_to_DER_cert(TEST_CERTIFICATE)).hexdigest()
                self.assertEqual(fingerprint, expected)
                self.assertEqual(await asyncio.wait_for(observed.get(), 3), b'')
