from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import requests
from portfolio_engine.cashflows.disclosure import Cache,FILE,IF

class ArchiveTransportTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.c=Cache(Path(self.temp.name))
        self.url=FILE+'1923811'
        self.host='www.e-disclosure.ru'
        self.raw=b'%PDF-test'
    def tearDown(self):
        self.temp.cleanup()
    def test_exact_fallback_then_cache(self):
        with patch.object(self.c,'pace'),patch.object(self.c,'request_bytes',side_effect=requests.ConnectionError('wire')),patch.object(self.c,'curl_archive',return_value=self.raw) as alt:
            blob,meta=self.c.read(self.url)
            self.assertEqual(blob,self.raw)
            self.assertEqual(meta['sha256'],sha256(self.raw).hexdigest())
            self.assertEqual(self.c.read(self.url),(blob,meta))
            alt.assert_called_once_with(self.url,self.host,35_000_000)
    def test_no_fallback_on_http_or_certificate_denial(self):
        for error in (requests.exceptions.SSLError('certificate'),requests.exceptions.ProxyError('proxy'),RuntimeError('HTTP 403'),RuntimeError('HTTP 429')):
            self.c.disabled.clear()
            with patch.object(self.c,'pace'),patch.object(self.c,'request_bytes',side_effect=error),patch.object(self.c,'curl_archive') as alt:
                with self.assertRaises(type(error)):self.c.read(self.url)
                alt.assert_not_called()
    def test_stop_after_two_double_failures(self):
        with patch.object(self.c,'pace'),patch.object(self.c,'request_bytes',side_effect=requests.ConnectTimeout()),patch.object(self.c,'curl_archive',side_effect=requests.ConnectionError()) as alt:
            for i in range(2):
                with self.assertRaises(requests.ConnectionError):self.c.read(FILE+str(i))
            self.assertIn(self.host,self.c.disabled)
            with self.assertRaisesRegex(RuntimeError,'deferred'):self.c.read(FILE+'3')
            self.assertEqual(alt.call_count,2)
            self.assertEqual(list(self.c.path.iterdir()),[])
    def test_only_exact_archive_url_alternate(self):
        with patch.object(self.c,'pace'),patch.object(self.c,'request_bytes',side_effect=requests.ConnectionError()),patch.object(self.c,'curl_archive') as alt:
            with self.assertRaises(requests.ConnectionError):self.c.read(IF+'hnfg/reports/msfo/2025')
            alt.assert_not_called()
        with self.assertRaises(ValueError):self.c.curl_archive('https://example.test/abc',self.host,35_000_000)
    def test_http_redirection_or_denial_and_bound(self):
        for code in (b'302',b'403',b'429'):
            self.c.disabled.clear()
            with patch('portfolio_engine.cashflows.disclosure.subprocess.run',return_value=SimpleNamespace(stdout=code,returncode=22)):
                with self.assertRaisesRegex(RuntimeError,'HTTP '+code.decode()):self.c.curl_archive(self.url,self.host,35_000_000)
            if code!=b'302':self.assertIn(self.host,self.c.disabled)
        with patch('portfolio_engine.cashflows.disclosure.subprocess.run',return_value=SimpleNamespace(stdout=b'200',returncode=63)):
            with self.assertRaisesRegex(ValueError,'oversized'):self.c.curl_archive(self.url,self.host,35_000_000)
    def test_actual_curl_command_safe_and_no_redirects(self):
        def fake(args,**kw):
            self.assertEqual(args[0:2],['curl','--disable'])
            self.assertNotIn('--location',args)
            self.assertNotIn('--insecure',args)
            self.assertIn('--fail',args)
            self.assertEqual(args[args.index('--max-redirs')+1],'0')
            self.assertEqual(args[args.index('--proto')+1],'=https')
            self.assertEqual(args[-1],self.url)
            Path(args[args.index('--output')+1]).write_bytes(self.raw)
            return SimpleNamespace(stdout=b'200',returncode=0)
        with patch('portfolio_engine.cashflows.disclosure.subprocess.run',side_effect=fake):
            self.assertEqual(self.c.curl_archive(self.url,self.host,100),self.raw)
    def test_invalid_fallback_format_not_cached(self):
        with patch.object(self.c,'pace'),patch.object(self.c,'request_bytes',side_effect=requests.ConnectionError()),patch.object(self.c,'curl_archive',return_value=b'<html>not an archive</html>'):
            with self.assertRaisesRegex(ValueError,'unexpected file type'):self.c.read(self.url)
        self.assertEqual(list(self.c.path.iterdir()),[])
