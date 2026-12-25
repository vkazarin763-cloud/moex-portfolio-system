import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock
from portfolio_engine.cashflows import ocr_page_cache as c

TSV=c.HEADER.decode()+'\n1\t1\t0\t0\t0\t0\t0\t0\t100\t100\t-1\t\n'

class CacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.pdf=self.root/'report.pdf';self.pdf.write_bytes(b'pdf')
        (self.root/'rus.traineddata').write_bytes(b'model')
        self.env=patch.dict(os.environ,PORTFOLIO_OCR_CACHE=str(self.root/'cache'),PORTFOLIO_OCR_CACHE_LOG=str(self.root/'log'))
        self.env.start();self.addCleanup(self.env.stop)
        self.tool=patch.object(c,'tool_identity',side_effect=lambda name,option:[name,'v1'])
        self.tool.start();self.addCleanup(self.tool.stop)
        self.compute=Mock(return_value=TSV)
    def get(self,page=1,dpi=200):
        return c.acquire(self.pdf,self.root,page,dpi,self.compute)
    def test_exact_reuse(self):
        self.assertEqual(self.get(),self.get());self.compute.assert_called_once()
        r=c.summarize(self.root/'log');self.assertEqual((r['computed'],r['hit']),(1,1))
    def test_distinct_inputs(self):
        self.get();self.get(1,300);self.get(2,200)
        self.pdf.write_bytes(b'pdf2');self.get()
        (self.root/'rus.traineddata').write_bytes(b'model2');self.get()
        with patch.object(c,'tool_identity',return_value=['new','v2']):self.get()
        self.assertEqual(self.compute.call_count,6)
    def test_corruption_and_wrong_key(self):
        self.get();p=next((self.root/'cache').glob('*.tsv'))
        p.write_bytes(p.read_bytes()+b'corrupt')
        self.get();p.write_bytes(b'bad\n'+p.read_bytes().split(b'\n',1)[1])
        self.get();self.assertEqual(self.compute.call_count,3)
    def test_failed_computation_not_cached(self):
        self.compute.side_effect=ValueError('bad OCR')
        with self.assertRaises(ValueError):self.get()
        self.assertFalse(list((self.root/'cache').glob('*.tsv')))
    def test_unavailable_cache(self):
        with patch.object(c,'atomic_write',side_effect=OSError):
            self.assertEqual(self.get(),TSV)
        self.assertEqual(c.summarize(self.root/'log')['write_failures'],1)
    def test_symlink_rejected(self):
        self.get();p=next((self.root/'cache').glob('*.tsv'));other=self.root/'untrusted'
        p.rename(other);p.symlink_to(other);self.get()
        self.assertEqual(self.compute.call_count,2);self.assertFalse(p.is_symlink())
    def test_disabled_cache(self):
        with patch.dict(os.environ,PORTFOLIO_OCR_CACHE=''):
            self.get();self.get()
        self.assertEqual(self.compute.call_count,2)
    def test_input_change_not_cached(self):
        def changed():
            self.pdf.write_bytes(b'changed');return TSV
        self.compute.side_effect=changed;self.get()
        self.assertFalse(list((self.root/'cache').glob('*.tsv')))
        self.assertEqual(c.summarize(self.root/'log')['write_failures'],1)
