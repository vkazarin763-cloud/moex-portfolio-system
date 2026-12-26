import json
import unittest
from decimal import Decimal as D
from datetime import date
from portfolio_engine.fundamentals.annual_cash_bridges import CATALOG, roll, derived, source_check, extract
from portfolio_engine.fundamentals.held_evidence_ledger import rows_from

class AnnualCashBridgeTest(unittest.TestCase):
    def test_rolling_window_is_not_annualization(self):
        annual=dict(cfo=[D(17),D(10)],purchases=[D(-20),D(-9)],lease_principal=[D(-3),D(-2)])
        current=dict(cfo=[D(15),D(18)],purchases=[D(-16),D(-11)],lease_principal=[D(-2),D(-1)])
        r=roll(annual,current)
        self.assertEqual(r['cfo_less_purchases'],D(-11));self.assertEqual(r['cfo_less_purchases_and_lease_principal'],D(-15))
    def test_advance_sensitivity_not_omitted(self):
        f=derived(dict(cfo=[D(20),D(10)],purchases=[D(-15),D(-10)],
          long_term_advances_received=[D(8),D(-1)],short_term_advances_received=[D(3),D(2)]))
        self.assertEqual(f['cfo_less_purchases_ex_customer_advance_changes'],[D(-6),D(-1)])
    def test_no_missing_rows_or_changed_hash(self):
        with self.assertRaises(ValueError):roll({'cfo':[D(5),D(6)]},{'cfo':[D(4),D(5)]})
        spec=json.loads(CATALOG.read_text())[0]
        with self.assertRaisesRegex(ValueError,'raw revision'):extract(b'x',spec,None)
    def test_direct_source_no_future_review(self):
        s=json.loads(CATALOG.read_text())[0]
        with self.assertRaisesRegex(ValueError,'future review'):source_check(s,{},date(2026,12,24))

    def test_explicit_mining_and_airline_financing_payments(self):
        a=dict(cfo=[D(30),D(10)],ppe=[D(-10),D(-3)],intangibles=[D(-2),D(-1)],exploration=[D(-3),D(-1)],lease_principal=[D(-4),D(-2)])
        x=derived(a)
        self.assertEqual(x['cfo_less_purchases_exploration_and_lease'],[D(11),D(3)])
        b=dict(cfo=[D(30),D(10)],purchases=[D(-10),D(-3)],financing_interest=[D(-8),D(-3)],financing_lease_interest=[D(-4),D(-1)],lease_principal=[D(-9),D(-2)])
        self.assertEqual(derived(b)['cfo_less_purchases_and_financing_payments'],[D(-1),D(1)])
        c=dict(cfo=[D(30),D(10)],purchases=[D(-10),D(-3)],construction_principal=[D(-21),D(-5)])
        self.assertEqual(derived(c)['cfo_less_purchases_and_construction_principal'],[D(-1),D(2)])

    def test_capitalized_interest_and_rnd_sensitivities_once(self):
        a=dict(cfo=[D(-10),D(5)],purchases=[D(-8),D(-7)],capitalized_interest=[D(-2),D(-1)],interest_paid=[D(-4),D(-3)])
        d=derived(a)
        self.assertEqual(d['cfo_less_purchases_and_capitalized_interest'],[D(-20),D(-3)])
        b=dict(cfo=[D(20),D(10)],purchases=[D(-5),D(-3)],rnd=[D(-2),D(-1)],other_long_assets=[D(-1),D(-1)])
        self.assertEqual(derived(b)['cfo_less_reported_purchases_rnd_other_assets'],[D(12),D(5)])

    def test_fresh_catalog_exact_revision_and_conflict(self):
        s=next(x for x in json.loads(CATALOG.read_text()) if x.get('fresh_catalog_source'))
        state={'progress':{}}
        source_check(s,state,date(2026,12,25))
        with self.assertRaisesRegex(ValueError,'fresh source revision'):
            source_check(dict(s,pdf_sha256='0'*64),state,date(2026,12,25))
        state['progress']['conflict']=dict(issuer=s['issuer'],year=2026,months=6,source={'sha256':'0'*64},pdf_sha256='0'*64)
        with self.assertRaisesRegex(ValueError,'conflicting archived revision'):
            source_check(s,state,date(2026,12,25))

    def test_currency_roll_rejects_mixed_inputs(self):
        a=dict(cfo=[D(30),D(10)],purchases=[D(-10),D(-3)])
        with self.assertRaisesRegex(ValueError,'cross-currency'):roll(a,a,'RUB','USD')
        self.assertEqual(roll(a,a,'USD','USD')['cfo_less_purchases'],D(33))

    def test_ledger_preserves_usd_and_rejects_mislabeled_rows(self):
        from copy import deepcopy
        specs=[x for x in json.loads(CATALOG.read_text()) if x['ticker']=='ENPG']
        a,b=specs
        state={'progress':{}}
        docs=[]
        for s in specs:
            d=date.fromisoformat(s['period'])
            state['progress'][s['key']]=dict(issuer=s['issuer'],ticker=s['ticker'],year=d.year,months=d.month,approved=False,eligible=False,source=dict(url=s['url'],sha256=s['raw_sha256'],retrieved_at='2026-12-25T00:00:00Z'),pdf_sha256=s['pdf_sha256'])
            fields={k:[D(30),D(10)] if k=='cfo' else [D(-5),D(-3)] for k in s['fields']}
            docs.append(dict(**{k:s[k] for k in ('ticker','issuer','period','url','raw_sha256','pdf_sha256','basis')},currency='USD',status='historical_primary_rows',fields_usd_million=fields))
        report=dict(as_of='2026-12-25',documents=docs,issuers=[dict(ticker=b['ticker'],issuer=b['issuer'],period=b['period'],basis=b['basis'],status='historical_cash_bridge_only',currency='USD',fields_usd_million=derived(docs[1]['fields_usd_million']),ttm_usd_million=roll(docs[0]['fields_usd_million'],docs[1]['fields_usd_million'],'USD','USD'))])
        result=rows_from('annual',report,state,{})
        self.assertEqual(result[0][2]['unit'],'USD million')
        bad=deepcopy(report);bad['documents'][0]['currency']='RUB'
        with self.assertRaisesRegex(ValueError,'currency mismatch'):rows_from('annual',bad,state,{})
        bad=deepcopy(report);bad['issuers'][0]['ttm_rub_million']=bad['issuers'][0]['ttm_usd_million']
        with self.assertRaisesRegex(ValueError,'currency mismatch'):rows_from('annual',bad,state,{})

    def test_software_creation_and_acquisitions_not_double_counted(self):
        x=derived(dict(cfo=[D(20),D(10)],ppe=[D(-5),D(-3)],intangibles=[D(-2),D(-1)],creation_intangibles=[D(-2),D(-1)],acquisitions=[D(-3),D(-2)]))
        self.assertEqual(x['purchases'],[D(-9),D(-5)])
        self.assertEqual(x['cfo_less_purchases_and_acquisitions'],[D(8),D(3)])

    def test_working_capital_sensitivity_not_a_forecast(self):
        f=derived(dict(cfo=[D(20),D(10)],purchases=[D(-5),D(-3)],
          inventory_change=[D(-2),D(1)],receivables_change=[D(-3),D(2)],payables_change=[D(8),D(1)]))
        self.assertEqual(f['cfo_less_purchases_ex_three_working_capital_changes'],[D(12),D(3)])
        del f['inventory_change']
        f.pop('cfo_less_purchases_ex_three_working_capital_changes')
        self.assertNotIn('cfo_less_purchases_ex_three_working_capital_changes',derived(f))

    def test_hnfg_fy_listing_publication_and_conflict(self):
        s=next(x for x in json.loads(CATALOG.read_text()) if x['id']=='HNFG-FY')
        cutoff=date(2026,12,26)
        source_check(s,{'progress':{}},cutoff)
        with self.assertRaisesRegex(ValueError,'future review'):
            source_check(s,{'progress':{}},date(2026,12,25))
        with self.assertRaisesRegex(ValueError,'publication date'):
            source_check(dict(s,posted='2026-12-27'),{'progress':{}},cutoff)
        state={'progress':{'conflict':dict(issuer=s['issuer'],year=2025,months=12,source={'sha256':'0'*64},pdf_sha256='0'*64)}}
        with self.assertRaisesRegex(ValueError,'conflicting archived revision'):
            source_check(s,state,cutoff)
