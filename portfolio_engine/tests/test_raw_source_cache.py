import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from portfolio_engine.cashflows.raw_source_cache import acquire, summarize, bounded_read

RAW=b'public filing fixture'
SHA=sha256(RAW).hexdigest()
class SourceCacheTest(unittest.TestCase):
    def test_isolated_vs_shared_repeated_sources(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);calls=[]
            def download():calls.append(1);return RAW
            with patch.dict(os.environ,{},clear=True):
                for role in ('fresh','annual','basis'):
                    self.assertEqual(acquire(SHA,1000,p/role/(SHA+'.raw'),download,role=role),RAW)
            self.assertEqual(len(calls),3)
            calls.clear()
            with patch.dict(os.environ,{'PORTFOLIO_SHARED_RAW_CACHE':str(p/'shared'),'PORTFOLIO_RAW_CACHE_LOG':str(p/'events')},clear=True):
                for role in ('fresh','annual','basis'):
                    self.assertEqual(acquire(SHA,1000,p/'new'/role/(SHA+'.raw'),download,role=role),RAW)
                self.assertEqual(len(calls),1)
                self.assertEqual(acquire(SHA,1000,None,download,role='basis'),RAW)
            self.assertEqual(len(calls),1)
            r=summarize(p/'events')
            self.assertEqual((r['cold_isolated_role_source_pairs'],r['cold_shared_deduplicated_source_count'],r['verified_network_fetches'],r['first_role_shared_hits']),(3,1,1,2))
    def test_repair_corrupt_cache_and_refuse_changed_source(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ,{},clear=True):
            p=Path(td)/'old.raw';p.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'revision'):acquire(SHA,1000,p,lambda:b'different')
            self.assertEqual(p.read_bytes(),b'changed')
            self.assertEqual(acquire(SHA,1000,p,lambda:RAW),RAW)
            self.assertEqual(p.read_bytes(),RAW)
    def test_concurrent_fetch_same_hash_once(self):
        with tempfile.TemporaryDirectory() as td,patch.dict(os.environ,{'PORTFOLIO_SHARED_RAW_CACHE':td},clear=True):
            calls=[]
            def downloader():calls.append(1);return RAW
            with ThreadPoolExecutor(max_workers=8) as pool:
                rows=list(pool.map(lambda i:acquire(SHA,1000,None,downloader,role=str(i)),range(16)))
            self.assertEqual(rows,[RAW]*16);self.assertEqual(len(calls),1)
    def test_legacy_migration_and_limits(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);legacy=p/'old';legacy.write_bytes(RAW)
            with patch.dict(os.environ,{'PORTFOLIO_SHARED_RAW_CACHE':str(p/'shared')},clear=True):
                self.assertEqual(acquire(SHA,45_000_000,legacy,lambda:None),RAW)
                with self.assertRaisesRegex(ValueError,'revision'):acquire(SHA,1,None,lambda:RAW)
            self.assertEqual(bounded_read(p/'shared'/(SHA+'.raw'),SHA,45_000_000),RAW)
    def test_symlink_and_invalid_hash(self):
        with tempfile.TemporaryDirectory() as td,patch.dict(os.environ,{},clear=True):
            p=Path(td);original=p/'file';original.write_bytes(RAW)
            link=p/'link';link.symlink_to(original)
            self.assertIsNone(bounded_read(link,SHA,1000))
            with self.assertRaises(ValueError):acquire('../not-hash',1000,None,lambda:RAW)
