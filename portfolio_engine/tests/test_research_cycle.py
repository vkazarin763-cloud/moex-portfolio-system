import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from portfolio_engine.downside_screen import DownsideSnapshot
from portfolio_engine.models import Evidence
from portfolio_engine.data.finam_news import FinamNewsEvent
from portfolio_engine.research_cycle import evaluate_and_record_virtual_short
NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)

def snap(**kw):
    v=dict(secid="SBER", observed_at=NOW-timedelta(seconds=30), price=D("250"),
      peak_20d=D("280"), return_5d_pct=D("-4"), return_20d_pct=D("-12"),
      benchmark_return_20d_pct=D("-2"), volume_ratio_20d=D("1.8"),
      spread_pct=D("0.3"), quote_age_seconds=30,
      negative_fundamental_evidence=False, negative_news_catalyst=False)
    v.update(kw)
    return DownsideSnapshot(**v)

def ev(p=NOW-timedelta(days=2), r=NOW-timedelta(hours=1)):
    return Evidence("issuer",p,r,"https://issuer.example/report","a"*64)

def news(p=NOW-timedelta(hours=1), r=NOW-timedelta(minutes=30)):
    return FinamNewsEvent(42,1,"source","Negative update","details",p,r,
      "https://news.example/42","ru",("SBER",),False,1)

class FakeTradeStore:
    def __init__(self, inserted=True):
        self.inserted = inserted
        self.calls = []
    def save_if_new(self, trade, *, evidence_keys=()):
        self.calls.append((trade, evidence_keys))
        return self.inserted


class ResearchCycleTests(unittest.TestCase):
    def run_cycle(self, **kw):
        args=dict(snapshot=snap(),decision_at=NOW,lot_size=10)
        args.update(kw)
        return evaluate_and_record_virtual_short(**args)
    def test_valid_news_opens_one_lot(self):
        x=self.run_cycle(news_events=[news()])
        self.assertTrue(x.assessment.eligible_for_research)
        self.assertEqual(x.trade.quantity,10)
        self.assertEqual(x.trade.thesis_id,x.thesis_id)
    def test_future_news_rejected(self):
        x=self.run_cycle(news_events=[news(p=NOW+timedelta(minutes=1))])
        self.assertIsNone(x.trade)
    def test_future_retrieval_rejected(self):
        x=self.run_cycle(fundamental_evidence=[ev(r=NOW+timedelta(minutes=1))])
        self.assertIsNone(x.trade)
    def test_future_quote_rejected(self):
        x=self.run_cycle(snapshot=snap(observed_at=NOW+timedelta(seconds=1)),news_events=[news()])
        self.assertIn("future_quote",x.exclusions)
    def test_quote_age_recomputed(self):
        x=self.run_cycle(snapshot=snap(observed_at=NOW-timedelta(minutes=10),quote_age_seconds=1),
                         news_events=[news()])
        self.assertIn("stale_quote",x.assessment.exclusions)
    def test_deleted_news_not_catalyst(self):
        e=FinamNewsEvent(42,2,"source","","",NOW-timedelta(hours=1),NOW,"","ru",
                         ("SBER",),True,2)
        self.assertIsNone(self.run_cycle(news_events=[e]).trade)
    def test_existing_thesis_prevents_duplicate(self):
        first=self.run_cycle(news_events=[news()])
        second=self.run_cycle(news_events=[news()],existing_thesis_ids={first.thesis_id})
        self.assertIsNone(second.trade)
        self.assertIn("duplicate_thesis_already_recorded",second.exclusions)
    def test_fundamental_evidence_can_trigger(self):
        self.assertIsNotNone(self.run_cycle(fundamental_evidence=[ev()]).trade)
    def test_persistent_store_receives_trade_and_evidence_keys(self):
        store = FakeTradeStore()
        x = self.run_cycle(news_events=[news()], trade_store=store)
        self.assertIsNotNone(x.trade)
        self.assertEqual(len(store.calls), 1)
        self.assertIn("N:source:42:1", store.calls[0][1])
    def test_persistent_conflict_does_not_return_unrecorded_trade(self):
        store = FakeTradeStore(inserted=False)
        x = self.run_cycle(news_events=[news()], trade_store=store)
        self.assertIsNone(x.trade)
        self.assertIn("duplicate_thesis_already_persisted", x.exclusions)

if __name__=="__main__":
    unittest.main()
