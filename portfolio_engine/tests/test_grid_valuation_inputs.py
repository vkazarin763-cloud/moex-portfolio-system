from datetime import date
from unittest import TestCase
from portfolio_engine.fundamentals.grid_valuation_inputs import cbr_curve, reconcile, derive, field_rows, PATTERNS, linked_publication, parse_plan, PUBLIC_EVIDENCE


def val(v,p=None):return dict(value=v,prior=v if p is None else p,label='exact',page=4)


def balanced():return dict(cash=val(10),assets=val(100),equity=val(60),liabilities=val(40),liabs_equity=val(100),borrow_long=val(15),borrow_short=val(5),restricted_cash=val(2),outstanding_end=val(100,101))


def curve_html(date='25.12.2026',cell='17,29',header=None):
    h=header or ['0,25','0,5','0,75','1','2','3','5','7','10','15','20','30']
    head=''.join('<th>'+v+'</th>' for v in h)
    cells=['14,00']*12;cells[8]=cell
    data=''.join('<td>'+v+'</td>' for v in [date]+cells)
    return (f'<table><tr><th>Дата</th><th>Срок до погашения, лет</th></tr><tr>{head}</tr><tr>{data}</tr></table>').encode()


class GridValuationInputsTests(TestCase):
    def test_exact_balance_and_conservative_cash(self):
        a=balanced(); rows,status=reconcile(a,a)
        self.assertEqual(status,'balanced_candidate')
        x=derive(dict(status=status,fields=rows),None)
        self.assertEqual(x['unadjusted_borrowings_minus_cash_thousand_rub'],10)
        self.assertEqual(x['reported_cash_less_targeted_cash_thousand_rub'],8)
        self.assertEqual(x['borrowings_minus_cash_less_targeted_cash_thousand_rub'],12)
        self.assertEqual(x['change_outstanding_vs_prior_year_end'],-1)
        self.assertNotIn('treasury_shares',x)
        self.assertNotIn('excess_cash',x)
    def test_conflicting_third_render_cannot_override(self):
        a=balanced();b={**a,'borrow_short':val(6)}
        rows,status=reconcile(a,b,a)
        self.assertEqual(status,'incomplete_balance');self.assertNotIn('borrow_short',rows)
    def test_missing_render_can_be_recovered_but_not_invented(self):
        a=balanced();b=balanced();b.pop('outstanding_end')
        rows,status=reconcile(a,b,a);self.assertEqual(rows['outstanding_end'],a['outstanding_end'])
        rows,status=reconcile(a,b);self.assertNotIn('outstanding_end',rows)
    def test_balance_identity_conflict(self):
        a=balanced();a['equity']=val(63)
        self.assertEqual(reconcile(a,a),({},'balance_identity_conflict'))
    def test_invalid_restricted_cash(self):
        a=balanced();a['restricted_cash']=val(99)
        self.assertEqual(reconcile(a,a),({},'restricted_cash_conflict'))
    def test_cbr_exact_column_date_and_units(self):
        x=cbr_curve(curve_html(),date(2026,12,25));self.assertEqual(x['ofz10y'],'0.1729');self.assertTrue(x['same_day'])
        y=cbr_curve(curve_html('24.12.2026'),date(2026,12,25));self.assertFalse(y['same_day'])
    def test_cbr_refuses_wrong_columns_future_and_stale(self):
        for h in (curve_html('26.12.2026'),curve_html('01.12.2026'),curve_html(header=['1','2']),curve_html(cell='abc')):
            with self.assertRaises(ValueError):cbr_curve(h,date(2026,12,25))

    def test_investment_plan_keeps_financing_and_accrual_separate(self):
        rows=[['Стоимостные и физические параметры','2026','2027','2028','2029'],['Объем финансирования, млн руб. с НДС','23 945','16 862','17 315','16 318'],['Объем освоения капитальных вложений, млн руб. без НДС','21 490','11 945','14 556','12 456']]
        html='<table>'+''.join('<tr>'+''.join('<td>'+x+'</td>' for x in r)+'</tr>' for r in rows)+'</table>'
        p=parse_plan(html.encode());self.assertEqual(p[1],dict(year=2027,financing_incl_vat_million_rub=16862,investment_accrual_ex_vat_million_rub=11945))
        self.assertNotIn('cash_capex',p[1])
    def test_listed_posting_binds_exact_revision(self):
        import json
        rows=json.loads(PUBLIC_EVIDENCE.read_text());e=rows['filings'][0]
        s={'progress':{e['key']:dict(issuer=e['issuer'],ticker=e['ticker'],year=2026,months=9,pdf_sha256=e['pdf_sha256'],source=dict(sha256=e['archive_sha256'],url=e['linked_file_url'],retrieved_at='2026-12-23T00:00:00+00:00'))}}
        self.assertEqual(len(linked_publication(s,rows,date(2026,12,25))),1)
        s['progress'][e['key']]['pdf_sha256']='a'*64
        self.assertFalse(linked_publication(s,rows,date(2026,12,25)))
