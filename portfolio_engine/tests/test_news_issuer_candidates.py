import unittest
from portfolio_engine.data.news_issuer_candidates import headline_candidates
class NewsIssuerTests(unittest.TestCase):
    def test_subsidiary(self):
        self.assertEqual(headline_candidates("Газпром нефть сообщила",{"GAZP","SIBN"}),{"SIBN"})
    def test_boundary(self):
        self.assertEqual(headline_candidates("Сбербанковский",{"SBER"}),set())
    def test_universe(self):
        self.assertEqual(headline_candidates("ЛУКОЙЛ",set()),set())
    def test_multiple(self):
        self.assertEqual(headline_candidates("Лукойл и Норникель",{"LKOH","GMKN"}),{"LKOH","GMKN"})

    def test_inventory_ambiguity(self):
        from portfolio_engine.data.news_issuer_candidates import inventory_aliases
        self.assertEqual(inventory_aliases([{"secid":"A","shortname":"Большая компания"},{"secid":"B","shortname":"Большая компания"}]),{})
    def test_inventory_boundary(self):
        from portfolio_engine.data.news_issuer_candidates import inventory_candidates
        self.assertEqual(inventory_candidates("Большая компания объявила",{"большая компания":"A"}),{"A"})
    def test_topics(self):
        from portfolio_engine.data.news_issuer_candidates import event_candidates
        self.assertEqual(event_candidates("Отчётность и дивиденды"),{"financial_reporting","dividends"})
