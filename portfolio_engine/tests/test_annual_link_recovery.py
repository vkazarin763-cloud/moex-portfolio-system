import unittest
from portfolio_engine.cashflows.disclosure import FILE,canonical_filing_link,parse_if
class AnnualLinkRecovery(unittest.TestCase):
    def test_both_hosts_and_quotes(self):
        for url in (FILE+'1923811','https://e-disclosure.ru/portal/FileLoad.ashx?Fileid=1923811'):
            for q in ('"',"'"):
                self.assertEqual(canonical_filing_link(f'<a href={q}{url}{q}>file</a>'),FILE+'1923811')
    def test_reject_lookalikes_and_queries(self):
        for url in ('https://e-disclosure.ru.example/portal/FileLoad.ashx?Fileid=123','http://e-disclosure.ru/portal/FileLoad.ashx?Fileid=123',FILE+'123&redirect=https://example.com',FILE+'123#fragment'):
            self.assertIsNone(canonical_filing_link(f'<a href="{url}">file</a>'))
    def test_duplicate_alias_same_document_not_ambiguous(self):
        self.assertEqual(canonical_filing_link(f'<a href="{FILE}123">file</a><a href="https://e-disclosure.ru/portal/FileLoad.ashx?Fileid=123">file</a>'),FILE+'123')
        self.assertIsNone(canonical_filing_link(f'<a href="{FILE}123">file</a><a href="{FILE}124">file</a>'))
    def test_actual_henderson_row_shape(self):
        html='<table><caption>МСФО: HNFG, 2025 год</caption><tr><th>Показатель</th><th>Единицы</th><th>2025 год</th><th>2024 год</th></tr><tr><td>Финансовый отчет</td><td>—</td><td>Документ<br/><a href="https://e-disclosure.ru/portal/FileLoad.ashx?Fileid=1923811">Открыть документ</a></td><td><a href="https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=1877339">Документ</a></td></tr></table>'
        a,b=parse_if(html,'HNFG','msfo',2025)
        self.assertEqual(a['document'],FILE+'1923811')
        self.assertEqual(b['document'],FILE+'1877339')
        self.assertFalse(a['eligible'])

class RecoveredArchiveTasks(unittest.TestCase):
    def test_exact_candidates_are_pending_and_never_approved(self):
        from portfolio_engine.cashflows.tasks import annual,pending_keys
        rows=dict(annual())
        keys=[k for k in rows if rows[k].get('discovery')=='provider_link_recovered_exact_archive_candidate']
        self.assertEqual(len(keys),7)
        self.assertEqual({rows[k]['ticker'] for k in keys},{'HNFG','MBNK','FIXR','GMKN','MRKV','UWGN','YDEX'})
        self.assertTrue(all(rows[k]['eligible'] is False and rows[k]['reviewed'] is False for k in keys))
        self.assertTrue(all(k in dict(pending_keys([],{})) for k in keys))
        self.assertTrue(all(len(rows[k]['archive']['sha256'])==64 and len(rows[k]['pdf_sha256'])==64 for k in keys))
        self.assertEqual(rows[next(k for k in keys if rows[k]['ticker']=='UWGN')]['lane'],'ocr')
