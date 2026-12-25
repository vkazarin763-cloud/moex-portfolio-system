from datetime import date
import unittest
from portfolio_engine.fundamentals import held_fundamental_coverage as m
from portfolio_engine.fundamentals import held_primary_source_pilot as s

CUTOFF=date(2026,12,25)
E={'research_only':True,'trading_enabled':False,'rows':[]}
def paper(positions):
    return {'research_only':True,'trading_enabled':False,'observed_at':'2026-12-25T10:00:00Z','book':{'positions':positions}}
def pos(i,reason='',qty=1):
    return dict(issuer=i,reason=reason,qty=qty,mark='100')
def rec(i,year,months):
    return dict(issuer=i,year=year,months=months,approved=False,eligible=False,ifrs_indicator=True,
                identity_candidate={'alias':'issuer'},issues=[],source={'retrieved_at':'2026-12-25T00:00:00Z','sha256':'a'*64},pdf_sha256='b'*64,observations={})
def v(n,prior=None,cur='RUB',method=None):
    a=dict(value=n,scale=6,currency=cur)
    if prior is not None:a['prior']=prior
    if method:a['method']=method
    return a
class Coverage(unittest.TestCase):
    def test_bank_wrong_fcf_and_unknown(self):
        p=paper({'VTBR':pos('INN:7702070139','negative FCF'), 'UNKNOWN':pos('INN:0000000000')})
        r=m.build({'progress':{},'index':[]},p,CUTOFF,E)
        self.assertEqual(r['summary']['bank_or_holding_fcf_review'],1)
        self.assertEqual(r['summary']['routed'],1)
        self.assertEqual(r['summary']['verified_valuations'],0)
        self.assertTrue(all(not x['eligible'] for x in r['rows']))
    def test_no_stale_fallback_duplicate(self):
        i='INN:7736216869';a=rec(i,2025,12);b=rec(i,2026,9)
        state={'index':[],'progress':{'old':a,'new':b,'duplicate':dict(b)}}
        r=m.build(state,paper({'PHOR':pos(i)}),CUTOFF,E)['rows'][0]
        self.assertEqual(r['next_action'],'resolve_duplicate_filing')
        self.assertEqual(r['candidate_keys'],['new','duplicate'])
        self.assertIsNone(r['archive_cash_ttm'])
    def test_cash_bridge_and_currency(self):
        i='INN:7736216869';a=rec(i,2025,12);b=rec(i,2026,9)
        a['observations']=dict(cfo=v(90),cash_capex=v(60,method='negative sum of combined'),combined=v(-60))
        b['observations']=dict(cfo=v(40,100),cash_capex=v(50,method='negative sum of combined'),combined=v(-50,-45))
        r=m.archive_cash_ttm([('a',a),('b',b)],[('b',b)])
        self.assertEqual(r['cfo_less_purchases'],'-35000000')
        self.assertFalse(r['approved'])
        b['observations']['combined']['currency']='USD'
        self.assertIsNone(m.archive_cash_ttm([('a',a),('b',b)],[('b',b)]))
    def test_future_and_unmapped(self):
        i='INN:7736216869';a=rec(i,2026,9);a['source']['retrieved_at']='2026-12-26T00:00:00Z'
        r=m.build({'index':[],'progress':{'a':a}},paper({'PHOR':pos(i)}),CUTOFF,E)
        self.assertEqual(r['summary']['with_archive'],0)
        self.assertEqual(r['rows'][0]['next_action'],'fetch_latest_primary')
    def test_duplicate_share_classes_grouped(self):
        i='INN:7702070139';p=paper({'VTBR':pos(i), 'OTHER':pos(i,qty=-2)})
        r=m.build({'index':[],'progress':{}},p,CUTOFF,E)
        self.assertEqual(r['summary']['positions'],2);self.assertEqual(r['summary']['issuers'],1)
        self.assertEqual(r['rows'][0]['gross_mark_rub'],'300')
        self.assertIsNone(r['rows'][0]['route_candidate'])
    def test_vtb_old_source_not_fresh(self):
        r=m.build({'index':[],'progress':{}},paper({'VTBR':pos('INN:7702070139')}),CUTOFF,E)
        x=dict(issuer='INN:7702070139',status='primary_annual_recovered_stale',approved=False,eligible=False,valuation_packet_ready=False,source_url=s.VTB,pdf_sha256=s.VTB_PDF,period_end='2025-12-31')
        m.attach_recovered(r,dict(research_only=True,trading_enabled=False,as_of=CUTOFF.isoformat(),rows=[x]))
        self.assertEqual(r['summary']['with_archive_or_recovered_primary'],1)
        self.assertEqual(r['summary']['fresh_archive_or_recovered_primary'],0)
        self.assertEqual(r['rows'][0]['next_action'],'fetch_newer_primary_bank_report')
        recent=rec('INN:7702070139',2026,9)
        r=m.build({'index':[],'progress':{'recent':recent}},paper({'VTBR':pos('INN:7702070139')}),CUTOFF,E)
        m.attach_recovered(r,dict(research_only=True,trading_enabled=False,as_of=CUTOFF.isoformat(),rows=[x]))
        self.assertEqual(r['rows'][0]['next_action'],'bank_capital_and_earnings')
    def test_recovered_gate(self):
        r=m.build({'index':[],'progress':{}},paper({'UWGN':pos('INN:7705522866')}),CUTOFF,E)
        x=dict(issuer='INN:7705522866',status='primary_interim_recovered_qualified_review',approved=False,eligible=False,valuation_packet_ready=False,source_url=s.UWGN,pdf_sha256=s.UWGN_HASH,review_qualified=True,period_end='2026-06-30')
        z=dict(research_only=True,trading_enabled=False,as_of=CUTOFF.isoformat(),rows=[x])
        m.attach_recovered(r,z);self.assertEqual(r['summary']['with_archive_or_recovered_primary'],1)
        self.assertEqual(r['rows'][0]['next_action'],'resolve_qualified_disclosure_and_annual_bridge')
        x['approved']=True
        with self.assertRaises(ValueError):m.attach_recovered(r,z)
class SourcePilot(unittest.TestCase):
    def test_numeric_rows(self):
        self.assertEqual(s.row(' Label  4   (1,234)   5,678','Label'),[-1234,5678])
        with self.assertRaises(ValueError):s.row(' Label  1   2\n Label  1   2','Label')
    def test_hash_revision_blocks(self):
        with self.assertRaisesRegex(ValueError,'source revision'):s.read_uwgn(b'not PDF')
        with self.assertRaisesRegex(ValueError,'archive hash'):s.read_phor(b'wrong',{},'1925210')
        with self.assertRaisesRegex(ValueError,'VTB archive revision'):s.read_vtb(b'wrong')
    def test_phor_bridge(self):
        a={k:[x,0] for k,x in dict(cfo=93114,purchases=-67296,capitalized_interest=-9280,rou_advances=-1545).items()}
        b=dict(cfo=[44590,108981],purchases=[-59442,-47676],capitalized_interest=[-6018,-7421],rou_advances=[-142,-410])
        r=s.phor_ttm(a,b);self.assertEqual(r['after_purchases'],-50339);self.assertEqual(r['after_capitalized_interest_and_rou_advances'],-59493)
