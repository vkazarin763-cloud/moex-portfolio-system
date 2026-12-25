from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from portfolio_engine.cashflows.ocr_cashflow_review import page_values,consensus,parse_amount_tokens,candidates,cache_is_current

# Small position-based OCR fixture. The engine is tested against source PDFs separately.
def page(*,reverse=False,unit='в тысячах российских рублей',duplicate=False,wrong_period=False):
    rows=['level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext','1\t1\t0\t0\t0\t0\t0\t0\t1000\t1400\t-1\t']
    def line(n,y,parts):
        for i,(x,t) in enumerate(parts,1):rows.append(f'5\t1\t1\t1\t{n}\t{i}\t{x}\t{y}\t20\t12\t95\t{t}')
    line(1,20,[(10,'ПАО'),(50,'Россети'),(100,'Урал')]);line(2,50,[(j*35,t) for j,t in enumerate('Промежуточный консолидированный отчет о движении денежных средств'.split())]);line(3,80,[(j*35,t) for j,t in enumerate(unit.split())]);line(4,110,[(100,'за'),(130,'девять'),(180,'месяцев,'),(240,'30'),(280,'июня' if wrong_period else 'сентября')]);line(5,150,[(680,'2025' if reverse else '2026'),(850,'2026' if reverse else '2025')]);line(6,420,[(50,'чистые'),(100,'денежные'),(150,'средства,'),(200,'полученные'),(250,'от'),(300,'операционной')]);line(7,450,[(50,'деятельности'),(650,'12'),(675,'345'),(825,'10'),(850,'000')]);line(8,600,[(50,'приобретение'),(150,'основных'),(220,'средств'),(270,'и'),(300,'нематериальных'),(400,'активов'),(650,'(5'),(675,'000)'),(825,'(4'),(850,'000}')]);
    if duplicate:line(9,650,[(50,'приобретение'),(150,'основных'),(220,'средств'),(270,'и'),(300,'нематериальных'),(400,'активов'),(650,'(5'),(675,'000)'),(825,'(4'),(850,'000}')])
    return '\n'.join(rows)

class OCRReviewTests(TestCase):
    def test_exact_columns_and_signed_numbers(self):
        a=page_values(page(),'Россети Урал',2026,9)
        self.assertEqual(a['cfo'][0]['value'],12345)
        self.assertEqual(a['cfo'][0]['prior'],10000)
        self.assertEqual(a['signed_purchases'][0]['value'],-5000)
        self.assertEqual(a['signed_purchases'][0]['prior'],-4000)
    def test_wrong_identity_units_period_order(self):
        for value in (page(reverse=True),page(unit='в миллионах российских рублей'),page(wrong_period=True)):
            self.assertEqual(page_values(value,'Россети Урал',2026,9),{})
        self.assertEqual(page_values(page(),'другая компания',2026,9),{})
    def test_duplicate_rows_are_ambiguous(self):
        a=page_values(page(duplicate=True),'Россети Урал',2026,9)
        self.assertEqual(len(a['signed_purchases']),2)
    def test_consensus_refuses_partial_or_conflict(self):
        a={'cfo':{'value':1,'prior':2,'page':1},'signed_purchases':{'value':-1,'prior':-2,'page':2}}
        self.assertEqual(consensus(a,a),a)
        self.assertIsNone(consensus(a,{'cfo':a['cfo']}))
        self.assertIsNone(consensus(a,{**a,'cfo':{'value':2,'prior':2,'page':1}}))
    def test_numeric_confidence_and_ambiguity(self):
        for t in ('1О00','(123','1.2'):
            with self.assertRaises(ValueError):parse_amount_tokens([{'text':t,'conf':95}])
        with self.assertRaises(ValueError):parse_amount_tokens([{'text':'120','conf':30}])
    def test_cache_timeout(self):
        import json
        with TemporaryDirectory() as d:
            p=Path(d)/'a.json';now=datetime.now(timezone.utc)
            self.assertFalse(cache_is_current(p,now));p.write_text(json.dumps(dict(status='blocked',checked_at=now.isoformat())))
            self.assertTrue(cache_is_current(p,now));self.assertFalse(cache_is_current(p,now+timedelta(days=2)))
            p.write_text(json.dumps(dict(status='unresolved')));self.assertTrue(cache_is_current(p,now+timedelta(days=2)))
    def test_bounded_latest_held_priority(self):
        p={'research_only':True,'trading_enabled':False,'book':{'positions':{'A':{'issuer':'I1','qty':5,'mark':10},'B':{'issuer':'I2','qty':20,'mark':10}}}}
        r=lambda i,m:dict(issuer=i,year=2026,months=m,source={},pdf_sha256='a'*64,observations={})
        s={'progress':{'old':r('I2',6),'a':r('I1',9),'b':r('I2',9)}}
        self.assertEqual(candidates(s,p,1,date(2026,12,25)),['b'])
        self.assertEqual(candidates(s,p,2,date(2027,12,25)),[])
