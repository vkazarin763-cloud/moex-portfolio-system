import json
import unittest
from datetime import date
from decimal import Decimal as D
from unittest.mock import patch
from portfolio_engine.fundamentals.remaining_corporate_sources import CATALOG, extract, report, verify_scanned_text
from portfolio_engine.fundamentals.held_evidence_ledger import rows_from
SPECS=json.loads(CATALOG.read_text())
def fixture(s):
    y,m=map(int,s['period'][:7].split('-'))
    return {'progress':{s['key']:dict(issuer=s['issuer'],ticker=s['ticker'],year=y,months=m,approved=False,eligible=False,pdf_sha256=s['pdf_sha256'],source=dict(url=s['url'],sha256=s['raw_sha256'],retrieved_at='2026-12-25T00:00:00Z'))}}
class RemainingTest(unittest.TestCase):
    def test_hash_rejected(self):
        with self.assertRaisesRegex(ValueError,'source revision'):extract(b'x',SPECS[0])
    def test_missing_archive_never_approved(self):
        r=report({'progress':{}},date(2026,12,25))
        self.assertTrue(all(x['status']=='blocked' and x['approved'] is False for x in r['rows']))
    def test_currency_mismatch_rejected(self):
        s=SPECS[2]
        row={**s,'status':'historical_native_rows','currency':'RUB'}
        with self.assertRaisesRegex(ValueError,'currency'):rows_from('remaining',{'rows':[row]},fixture(s),{})
    def test_results_excerpt_numeric_stays_limited(self):
        s=SPECS[0]
        row={**s,'status':'historical_results_excerpt','fields_million':{k:[1,2] for k in s['fields']}}
        e=rows_from('remaining',{'rows':[row]},fixture(s),{})[0][2]
        self.assertEqual(e['kind'],'limited_scope_historical')
        self.assertEqual(e['unit'],'RUB million')
    def test_cash_bridge_and_usd_preserved(self):
        s=SPECS[2]
        fields={k:[1,2] for k in s['fields']}
        fields.update(cfo=[1276,1506],ppe=[-996,-950],intangibles=[-7,-13],cfo_less_reported_purchases=[273,543])
        row={**s,'status':'historical_native_rows','fields_million':fields}
        e=rows_from('remaining',{'rows':[row]},fixture(s),{})[0][2]
        self.assertEqual(e['unit'],'USD million')
        fields['cfo_less_reported_purchases'][0]=274
        with self.assertRaisesRegex(ValueError,'cash bridge'):rows_from('remaining',{'rows':[row]},fixture(s),{})

    def test_scanned_prior_cfo_reconciliation_and_exact_reviewed_correction(self):
        s=SPECS[-1]
        text="""ПАО ТЕПЛАНТ ВОСТОК 30 июня 2026 года
отчет о движении денежных средств (в тысячах российских рублей)
Чистые денежные средства, полученные от/ (321 744) (190 296)
Приобретение основных средств (66 000) (176 572)
Итого потоки денежных средств, полученных от (303 911) (659 728)
Проценты уплаченные - (29 920)
Налог на прибыль уплаченный (17 833) (100 648)
"""
        self.assertEqual(verify_scanned_text(text,s)['cfo'],[D('-321.744'),D('-790.296')])
        with self.assertRaisesRegex(ValueError,'scan row values'):verify_scanned_text(text.replace('190 296','191 296'),s)
