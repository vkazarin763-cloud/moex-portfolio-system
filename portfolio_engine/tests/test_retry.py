import json
import unittest
from datetime import datetime,timezone
from portfolio_engine.cashflows.statement_rows import identity, variants, extract_rows
from portfolio_engine.cashflows.tasks import interim,pending_keys,annual,VERSION
from portfolio_engine.cashflows.feed import reviewed_rows
from portfolio_engine.cashflows.preflight import pending
from portfolio_engine.cashflows.quarter_index import parse


class Retry(unittest.TestCase):
    def test_identity(self):
        names=set(variants(["ПАО Газпром","Газпром (Gazprom)"]))
        self.assertTrue(identity(["PJSC Gazprom"],"1234567890",names))
        self.assertTrue(identity(["ИНН 1234567890"],"1234567890",set()))
        self.assertFalse(identity(["ИНН 1234567891 Газпром"],"1234567890",names))
        self.assertFalse(identity(["Газпромбанк"],"1234567890",names))

    def test_periods(self):
        page="""Consolidated statement of financial position
31 December 2025 2024 in millions of Russian roubles
Total assets   1,000   800
Total liabilities   900  600
Total equity   200   200
Current borrowings   400   300
Non-current borrowings   100   100"""
        values,issues=extract_rows([page],2025)
        self.assertIn("balance mismatch",issues)
        self.assertEqual(values["debt"]["value"],500)
        self.assertFalse(extract_rows([page.replace("millions","")],2025)[0])
        self.assertFalse(extract_rows([page],2024)[0])

    def test_operating(self):
        page="""Консолидированный отчет о движении денежных средств
за год 2025 2024 в миллионах рублей
Денежные потоки от операционной деятельности  500   400
Налог на прибыль    (100)   (50)
Чистые денежные потоки от операционной деятельности  400   350
Инвестиционная деятельность
Приобретение основных средств  (300)   (200)
Приобретение нематериальных активов  (50)   (40)"""
        vals,issues=extract_rows([page],2025)
        self.assertEqual(vals["fcf_proxy"]["value"],50)
        self.assertFalse(issues)

    def test_keys(self):
        row={"ticker":"ABC","issuer":"INN:1","name":"Example","quarters":{"2026Q1":{
            "candidate":"https://www.e-disclosure.ru/portal/FileLoad.ashx?Fileid=110"}}}
        state={k:dict(version=VERSION) for k,_ in annual()}
        self.assertFalse(list(pending_keys([],state)))
        key=next(interim([row]))[0]
        self.assertEqual(len(list(pending_keys([row],state))),1)
        state[key]=dict(version=VERSION,retry=True,attempts=3)
        self.assertFalse(list(pending_keys([row],state)))
        row["quarters"]["2026Q2"]=row["quarters"]["2026Q1"]
        self.assertFalse(list(interim([row])))
        self.assertFalse(pending(dict(index=[],progress=state),datetime.now(timezone.utc)))

    def test_gate(self):
        rows=reviewed_rows({"rows":{"A":{"approved":True}},"reviewed_packets":{"A":{"approved":False},"B":{}}},datetime.now(timezone.utc))
        self.assertEqual(rows,{"A":{"approved":False}})
        with self.assertRaises(ValueError):
            parse("<h1>Another issuer</h1>","ABC")
