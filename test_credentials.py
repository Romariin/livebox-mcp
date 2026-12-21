import os
import subprocess
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from livebox_credentials import _keychain_password, password_for


URL = 'http://192.168.1.1/'


class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(_keychain_password.cache_clear)
        self.run = self.enterContext(patch('livebox_credentials.subprocess.run'))
        self.enterContext(patch.dict(os.environ, {'LIVEBOX_KEYCHAIN': '1'}, clear=True))
        self.enterContext(patch('livebox_credentials.sys.platform', 'darwin'))

    def test_mounted_secret_rotation_and_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'secret'
            os.environ.update(LIVEBOX_PASSWORD_FILE=str(path), LIVEBOX_PASSWORD='stale')
            with self.assertRaisesRegex(ValueError, 'LIVEBOX_PASSWORD_FILE'):
                password_for(URL)
            for raw, expected in [(b'  foo \r\n', '  foo '), (b'bar', 'bar')]:
                path.write_bytes(raw)
                self.assertEqual(password_for(URL), expected)
            for invalid in (b'', b'\n', b'one\ntwo', b'\xff', b'abc\x00'):
                path.write_bytes(invalid)
                with self.assertRaisesRegex(ValueError, 'LIVEBOX_PASSWORD_FILE'):
                    password_for(URL)
            self.run.assert_not_called()

    def test_environment_takes_priority(self):
        os.environ['LIVEBOX_PASSWORD'] = ' test\t '
        for url in (URL, 'http://127.0.0.1:8080/'):
            self.assertEqual(password_for(url), ' test\t ')
        self.run.assert_not_called()

    def test_keychain_requires_explicit_opt_in(self):
        del os.environ['LIVEBOX_KEYCHAIN']
        self.assertIsNone(password_for(URL))
        for value in ('', '0', 'true', '1 '):
            os.environ['LIVEBOX_KEYCHAIN'] = value
            self.assertIsNone(password_for(URL))
        self.run.assert_not_called()

    def test_other_platforms(self):
        for platform in ('linux', 'win32'):
            with patch('livebox_credentials.sys.platform', platform):
                self.assertIsNone(password_for(URL))
        self.run.assert_not_called()

    def test_unexpected_destination(self):
        for url in ('http://192.168.1.2/', 'https://192.168.1.1/', 'http://192.168.1.1:80/',
                    'http://192.168.1.1@example.org/', 'http://192.168.1.1.example.org/',
                    URL + '/', URL + 'admin', URL + '?x', URL + '#x', URL + '\n'):
            with self.subTest(url=url):
                self.assertIsNone(password_for(url))
        self.run.assert_not_called()

    def test_keychain_preserves_whitespace(self):
        for url in (URL, URL.rstrip('/')):
            with self.subTest(url=url):
                self.run.return_value.stdout = ' é\t \n'.encode()
                self.assertEqual(password_for(url), ' é\t ')
                self.assertEqual(self.run.call_args.args[0], [
                    '/usr/bin/security', 'find-generic-password', '-s', 'livebox-mcp:192.168.1.1',
                    '-a', 'admin', '-w',
                ])
                self.assertFalse(self.run.call_args.kwargs.get('shell', False))
                self.assertEqual(self.run.call_args.kwargs['stderr'], subprocess.DEVNULL)
                self.assertTrue(self.run.call_args.kwargs['check'])

    def test_retry_after_cancellation_then_reuse(self):
        self.run.side_effect = [subprocess.CalledProcessError(1, 'security'),
                                subprocess.CompletedProcess([], 0, stdout=b'example\n')]
        self.assertIsNone(password_for(URL))
        self.assertEqual(password_for(URL), 'example')
        self.assertEqual(password_for(URL), 'example')
        self.assertEqual(self.run.call_count, 2)
        self.assertIsNone(password_for('http://127.0.0.1/'))

    def test_empty_or_invalid_output(self):
        for output in (b'', b'\n', b'\xff\n'):
            self.run.return_value.stdout = output
            self.assertIsNone(password_for(URL))

    def test_keychain_errors_and_cancellation(self):
        for error in (FileNotFoundError('private'), subprocess.TimeoutExpired('security', 30, output=b'private'),
                      subprocess.CalledProcessError(128, 'security', output=b'private', stderr=b'private')):
            with self.subTest(error=type(error).__name__), self.assertNoLogs():
                self.run.side_effect = error
                self.assertIsNone(password_for(URL))
