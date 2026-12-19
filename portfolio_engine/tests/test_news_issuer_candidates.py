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
