from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
import unittest

from portfolio_engine.paper.book import initial
from portfolio_engine.paper.experimental import validate_selection, packets, select_batches, financial_counterpoints
from portfolio_engine.tests.entry_fixture import cycle, bind
from unittest.mock import patch

NOW=datetime(2026,12,22,10,0,tzinfo=timezone.utc)

def envelope(**kwargs):
    return dict(research_only=True,trading_enabled=False,**kwargs)

def gate(**changes):
    return dict(dict(ticker="TEST",issuer_key="INN:0000000001",hypothesis="LONG_RESEARCH",
                broker_direction_pass=True,broker_identity_pass=True,listing_pass=True,
                paper_research_allowed=True,trade_lot_size="10",execution_allowed=False),**changes)

def quotes(now=NOW,bid="99.9",ask="100"):
    return envelope(quotes={"TEST":dict(timestamp=now.isoformat(),bid=bid,ask=ask)})

ITEM=dict(ticker="TEST",reason="Условная гипотеза",risk="Период данных не подтвержден")
OPEN=dict(open=[ITEM],close=[])
CLOSE=dict(open=[],close=[ITEM])
WAIT=dict(open=[],close=[])

class PilotTests(unittest.TestCase):
    def run_cycle(self,prev=None,g=None,q=None,choice=None,now=NOW):
        return cycle(prev if prev is not None else initial(D("100000")),
                     envelope(rows=[g if g is not None else gate()]),
                     q if q is not None else quotes(),
                     choice if choice is not None else OPEN,now)[0]

    def test_one_lot_cash_and_bid_mark(self):
        b=self.run_cycle()
        self.assertEqual(b["positions"]["TEST"]["qty"],10)
        self.assertEqual(D(b["cash"]),D("99000"))
        self.assertEqual(D(b["equity"]),D("99999"))
        self.assertEqual(D(b["unrealized"]),D("-1"))
        self.assertTrue(b["valuation_complete"])
        self.assertFalse(b["fills"][0]["execution_allowed"])

    def test_no_fresh_quote_or_failed_gate(self):
        for g,q in ((gate(),quotes(NOW-timedelta(seconds=121))),
                    (gate(broker_direction_pass=False),quotes()),
                    (gate(listing_pass=False),quotes()),
                    (gate(paper_research_allowed=False),quotes()),
                    (gate(hypothesis="SHORT_RESEARCH"),quotes()),
                    (gate(trade_lot_size="1000"),quotes())):
            with self.subTest(g=g,q=q):
                self.assertFalse(self.run_cycle(g=g,q=q)["positions"])

    def test_stale_mark_no_duplicate(self):
        b=self.run_cycle()
        next_book=self.run_cycle(prev=b,q=envelope(quotes={}),now=NOW+timedelta(minutes=3))
        self.assertEqual(len(next_book["fills"]),1)
        self.assertEqual(next_book["equity"],b["equity"])
        self.assertFalse(next_book["valuation_complete"])
        self.assertEqual(next_book["stale_marks"],["TEST"])

    def test_long_valuation_age_does_not_relax_execution(self):
        b=self.run_cycle()
        later=NOW+timedelta(minutes=10)
        for age in (120,121,300,301):
            with self.subTest(age=age):
                q=quotes(later-timedelta(seconds=age),"101","101.1")
                result=self.run_cycle(prev=b,q=q,choice=WAIT,now=later)
                self.assertEqual(result["valuation_complete"],age<=300)
                self.assertEqual(result["delayed_long_marks"],["TEST"] if 120<age<=300 else [])
                self.assertEqual(D(result["positions"]["TEST"]["mark"]),D("101" if age<=300 else "99.9"))
                if age>120:
                    self.assertFalse(self.run_cycle(q=q,now=later)["positions"])
                    closed=self.run_cycle(prev=b,q=q,choice=CLOSE,now=later)
                    self.assertIn("TEST",closed["positions"])
                    self.assertEqual(len(closed["fills"]),1)

    def test_delayed_long_keeps_spread_and_monotonic_mark_checks(self):
        b=self.run_cycle()
        later=NOW+timedelta(minutes=3)
        for q in (quotes(later-timedelta(seconds=150),"101","102"),
                  quotes(NOW-timedelta(seconds=1),"101","101.1")):
            result=self.run_cycle(prev=b,q=q,choice=WAIT,now=later)
            self.assertFalse(result["valuation_complete"])
            self.assertEqual(result["positions"]["TEST"]["mark"],b["positions"]["TEST"]["mark"])

    def test_delayed_short_remains_stale_and_stressed(self):
        g=gate(hypothesis="SHORT_RESEARCH",short_model_pass=True)
        b=self.run_cycle(g=g)
        later=NOW+timedelta(minutes=5)
        q=quotes(later-timedelta(seconds=180),"101","101.1")
        result=self.run_cycle(prev=b,g=g,q=q,choice=WAIT,now=later)
        self.assertFalse(result["valuation_complete"])
        self.assertEqual(result["delayed_long_marks"],[])
        self.assertEqual(result["positions"]["TEST"]["mark"],b["positions"]["TEST"]["mark"])
        self.assertEqual(D(result["short_reserved_cash"]),D("3000"))
        self.assertEqual(D(result["stale_short_extra_reserve"]),D("1000"))

    def test_close_at_bid_with_fee_without_short_permission(self):
        b=self.run_cycle()
        later=NOW+timedelta(minutes=1)
        result=self.run_cycle(prev=b,g=gate(hypothesis="SHORT_RESEARCH",broker_direction_pass=False),
                              q=quotes(later,"110","110.1"),choice=CLOSE,now=later)
        self.assertFalse(result["positions"])
        self.assertEqual(D(result["broker"]),D("3.08"))
        self.assertEqual(D(result["equity"]),D("100096.92"))
        self.assertEqual(D(result["net_realized"]),D("96.92"))

    def test_close_cannot_use_quote_older_than_latest_mark(self):
        first=self.run_cycle()
        newer=NOW+timedelta(seconds=80)
        marked=self.run_cycle(prev=first,q=quotes(newer,"101","101.1"),choice=WAIT,now=newer)
        later=NOW+timedelta(seconds=90)
        replay=quotes(NOW+timedelta(seconds=20),"102","102.1")
        result,decisions=cycle(marked,envelope(rows=[gate()]),replay,CLOSE,later)
        self.assertIn("TEST",result["positions"])
        self.assertEqual(len(result["fills"]),1)
        self.assertIn("quote_older_than_position_mark",decisions[0]["blockers"])

    def test_same_timestamp_conflicting_mark_cannot_close(self):
        first=self.run_cycle()
        newer=NOW+timedelta(seconds=60)
        marked=self.run_cycle(prev=first,q=quotes(newer,"101","101.1"),choice=WAIT,now=newer)
        later=newer+timedelta(seconds=1)
        result,decisions=cycle(marked,envelope(rows=[gate()]),quotes(newer,"102","102.1"),CLOSE,later)
        self.assertIn("conflicting_same_time_quote",decisions[0]["blockers"])
        self.assertEqual(result["positions"]["TEST"]["mark"],"101")
        self.assertFalse(result["valuation_complete"])

    def test_reopen_cannot_replay_older_quote(self):
        first=self.run_cycle()
        later=NOW+timedelta(seconds=80)
        closed=self.run_cycle(prev=first,q=quotes(later,"101","101.1"),choice=CLOSE,now=later)
        result,decisions=cycle(closed,envelope(rows=[gate()]),quotes(NOW+timedelta(seconds=30)),
                               OPEN,later+timedelta(seconds=10))
        self.assertEqual(len(result["fills"]),2)
        self.assertFalse(result["positions"])
        self.assertIn("quote_not_newer_than_last_fill",decisions[0]["blockers"])

    def test_paper_cycle_rejects_duplicate_or_live_flag_inputs(self):
        for rows,choice in (([gate(),gate()],WAIT),
                            ([gate(execution_allowed=True)],WAIT),
                            ([gate()],dict(open=[ITEM],close=[ITEM]))):
            with self.subTest(rows=rows,choice=choice),self.assertRaises(ValueError):
                cycle(initial(D("100000")),envelope(rows=rows),quotes(),choice,NOW)

    def test_incomplete_valuation_does_not_create_positive_drawdown(self):
        names=["TEST","NEXT"]
        rows=[gate(ticker=t,issuer_key=f"INN:{names.index(t):010d}") for t in names]
        q=envelope(quotes={t:dict(timestamp=NOW.isoformat(),bid="99.9",ask="100") for t in names})
        b,_=cycle(initial(D("100000")),envelope(rows=rows),q,
                  dict(open=[dict(ITEM,ticker=t) for t in names],close=[]),NOW)
        later=NOW+timedelta(minutes=1)
        result,_=cycle(b,envelope(rows=rows),quotes(later,"105","105.1"),WAIT,later)
        self.assertFalse(result["valuation_complete"])
        self.assertTrue(result["drawdown_provisional"])
        self.assertEqual(D(result["drawdown"]),D(0))
        self.assertEqual(result["peak"],b["peak"])

    def test_invalid_selection_and_real_flag(self):
        batch=[dict(ticker="TEST",open_candidate=False,held=False)]
        with self.assertRaises(ValueError):
            validate_selection(OPEN,batch)
        with self.assertRaises(ValueError):
            cycle(initial(D("100000")),dict(research_only=True,trading_enabled=True,rows=[]),
                  quotes(),WAIT,NOW)

    def test_dynamic_positions_and_cash_limit(self):
        names=[f"T{i}" for i in range(12)]
        rows=[gate(ticker=t,issuer_key=f"INN:{names.index(t):010d}",trade_lot_size="90") for t in names]
        q=envelope(quotes={t:dict(timestamp=NOW.isoformat(),bid="99.9",ask="100") for t in names})
        choice=dict(open=[dict(ITEM,ticker=t) for t in names],close=[])
        b,decisions=cycle(initial(D("100000")),envelope(rows=rows),q,choice,NOW)
        self.assertEqual(len(b["positions"]),11)
        self.assertEqual(D(b["cash"]),D("1000"))
        self.assertEqual(decisions[-1]["status"],"lot_exceeds_pilot_budget")
        self.assertTrue(all(not f["execution_allowed"] for f in b["fills"]))

    def test_packets_do_not_hide_candidates_after_five_positions(self):
        names=[f"T{i}" for i in range(12)]
        rows=[gate(ticker=t,issuer_key=f"INN:{names.index(t):010d}") for t in names]
        book={"positions":{t:dict(issuer=f"INN:{names.index(t):010d}",reason="thesis") for t in names[:7]}}
        preflight=envelope(rows=rows)
        r=bind(book,preflight,quotes(),WAIT,NOW).review
        batch=packets(r.data,r.hypotheses,preflight,r.direction,book,cutoff=r.cutoff,root=r.root,financial=r.financial)
        self.assertEqual(len(batch),12)
        self.assertEqual(sum(r["held"] for r in batch),7)
        self.assertEqual(sum(r["open_candidate"] for r in batch),5)

    def test_batches_review_all_and_preserve_deferred(self):
        rows=[dict(ticker=f"T{i}",held=i<9,open_candidate=i>=9) for i in range(18)]
        calls=[]
        def fake(batch,prev):
            calls.append(batch)
            return dict(status="completed",selection=dict(open=[dict(ITEM,ticker=r["ticker"]) for r in batch if r["open_candidate"]],close=[]))
        with patch("portfolio_engine.paper.experimental.select",side_effect=fake):
            result=select_batches(rows,{})
            self.assertEqual(set(result["reviewed_tickers"]),{r["ticker"] for r in rows})
            self.assertEqual(len(result["selection"]["open"]),9)
            self.assertTrue(all(len(b)<=4 for b in calls))
            self.assertEqual(result["status"],"completed")
            deferred=select_batches(rows,{},budget_seconds=0)
            self.assertEqual(deferred["status"],"unavailable")
            self.assertEqual(set(deferred["deferred_tickers"]),{r["ticker"] for r in rows})
            self.assertEqual(deferred["selection"],WAIT)

    def test_short_entry_exit_and_borrow(self):
        g=gate(hypothesis="SHORT_RESEARCH",short_model_pass=True)
        b=self.run_cycle(g=g)
        self.assertEqual(b["positions"]["TEST"]["qty"],-10)
        self.assertEqual(D(b["cash"]),D("100996.20"))
        self.assertEqual(D(b["available_cash"]),D("98996.20"))
        self.assertEqual(D(b["equity"]),D("99996.20"))
        self.assertEqual(D(b["broker"]),D("2.80"))
        later=NOW+timedelta(days=1)
        result=self.run_cycle(prev=b,g=g,q=quotes(later,"90","90.1"),choice=CLOSE,now=later)
        self.assertFalse(result["positions"])
        self.assertEqual(D(result["borrow"]),D(".3562"))
        self.assertEqual(D(result["gross_realized"]),D("98"))
        self.assertEqual(D(result["equity"]),D("100094.8438"))
        self.assertEqual(result["fills"][-1]["action"],"close")
        self.assertEqual(result["fills"][-1]["direction"],"SHORT")
        self.assertEqual(D(result["fills"][-1]["borrow_cost"]),D(".3562"))

    def test_stale_short_allows_long_only_with_stress_reserve(self):
        b=self.run_cycle(g=gate(hypothesis="SHORT_RESEARCH",short_model_pass=True))
        later=NOW+timedelta(minutes=1)
        g=gate(ticker="NEXT",issuer_key="INN:0000000002")
        q=envelope(quotes={"NEXT":dict(timestamp=later.isoformat(),bid="99.9",ask="100")})
        choice=dict(open=[dict(ITEM,ticker="NEXT")],close=[])
        result,decisions=cycle(b,envelope(rows=[g]),q,choice,later)
        self.assertEqual(set(result["positions"]),{"TEST","NEXT"})
        self.assertEqual(decisions[0]["status"],"indicative_open")
        self.assertFalse(result["valuation_complete"])
        self.assertEqual(D(result["short_reserved_cash"]),D("3000"))
        self.assertEqual(D(result["stale_short_extra_reserve"]),D("1000"))
        g.update(hypothesis="SHORT_RESEARCH",short_model_pass=True)
        result,decisions=cycle(b,envelope(rows=[g]),q,choice,later)
        self.assertEqual(set(result["positions"]),{"TEST"})
        self.assertIn("stale_short_blocks_new_short",decisions[0]["blockers"])

    def test_stale_short_age_and_stress_budget_block_long(self):
        b=self.run_cycle(g=gate(hypothesis="SHORT_RESEARCH",short_model_pass=True))
        g=gate(ticker="NEXT",issuer_key="INN:0000000002")
        choice=dict(open=[dict(ITEM,ticker="NEXT")],close=[])
        later=NOW+timedelta(days=2)
        q=envelope(quotes={"NEXT":dict(timestamp=later.isoformat(),bid="99.9",ask="100")})
        result,decisions=cycle(b,envelope(rows=[g]),q,choice,later)
        self.assertIn("short_mark_older_than_24h_or_invalid",decisions[0]["blockers"])
        self.assertEqual(set(result["positions"]),{"TEST"})
        # Increase last observed short liability to a stress deficit, keeping the ledger consistent.
        b["positions"]["TEST"]["mark"]="40000"
        later=NOW+timedelta(minutes=1)
        q=envelope(quotes={"NEXT":dict(timestamp=later.isoformat(),bid="99.9",ask="100")})
        result,decisions=cycle(b,envelope(rows=[g]),q,choice,later)
        self.assertIn("reserve_deficit",decisions[0]["blockers"])
        self.assertEqual(set(result["positions"]),{"TEST"})
        self.assertTrue(result["reserve_deficit"])

    def test_short_proceeds_cannot_fund_additional_positions(self):
        names=[f"T{i}" for i in range(12)]
        rows=[gate(ticker=t,issuer_key=f"INN:{names.index(t):010d}",hypothesis="SHORT_RESEARCH",short_model_pass=True,trade_lot_size="90") for t in names]
        q=envelope(quotes={t:dict(timestamp=NOW.isoformat(),bid="99.9",ask="100") for t in names})
        choice=dict(open=[dict(ITEM,ticker=t) for t in names],close=[])
        result,decisions=cycle(initial(D("100000")),envelope(rows=rows),q,choice,NOW)
        self.assertEqual(len(result["positions"]),11)
        self.assertGreater(D(result["cash"]),D("100000"))
        self.assertGreaterEqual(D(result["available_cash"]),0)
        self.assertEqual(decisions[-1]["status"],"lot_exceeds_pilot_budget")

    def test_financial_counterpoints(self):
        flags=financial_counterpoints({"net_income":"10","fcf":"-2","netdebt_ebitda":"0.21"},"SHORT")
        self.assertIn("positive_profit_negative_fcf_check_capex_and_working_capital",flags)
        self.assertIn("low_nonnegative_net_debt_to_ebitda_counterpoint_to_debt_thesis",flags)
        self.assertEqual(financial_counterpoints({"netdebt_ebitda":"NaN","fcf":None},"SHORT"),[])
        self.assertIn("negative_net_debt_positive_leverage_check_period_and_ebitda_sign",financial_counterpoints({"net_debt":-1,"netdebt_ebitda":2},"SHORT"))

if __name__=="__main__":
    unittest.main()
