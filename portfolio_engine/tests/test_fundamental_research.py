import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

from portfolio_engine.data.moex_iss import MoexQuote
from portfolio_engine.fundamentals.research import assess_fundamentals, execution_gate
from portfolio_engine.fundamentals.statements import FinancialStatement


NOW = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)


def statement(metrics=None, *, published=NOW - timedelta(days=1), retrieved=NOW):
    values = metrics or {
        "revenue": D("100"), "net_income": D("10"),
        "total_assets": D("200"), "equity": D("80"),
        "total_debt": D("40"), "operating_cash_flow": D("12"),
    }
    return FinancialStatement(
        issuer_id="issuer-1", instrument="SBER", statement_type="IFRS",
        period_start=NOW - timedelta(days=365), period_end=NOW - timedelta(days=1),
        published_at=published, retrieved_at=retrieved,
        currency="RUB", unit="million", metrics=values,
        source_url="https://issuer.example/report.xlsx",
        source_hash="a" * 64,
    )


class FundamentalResearchTests(unittest.TestCase):
    def test_fundamental_assessment_does_not_need_quote_or_market_session(self):
        result = assess_fundamentals("SBER", [statement()], decision_at=NOW)
        self.assertEqual(result.status, "ready_for_fundamental_scoring")
        self.assertEqual(result.statements_considered, 1)
        # No quote, candles or session argument exists in the fundamental API.

    def test_missing_statements_are_explicitly_insufficient_not_zero_filled(self):
        result = assess_fundamentals("SBER", [], decision_at=NOW)
        self.assertEqual(result.status, "insufficient_fundamental_data")
        self.assertEqual(result.available_metrics, ())
        self.assertEqual(len(result.missing_metrics), 6)

    def test_future_published_or_retrieved_statement_is_excluded(self):
        future = statement(published=NOW + timedelta(hours=1), retrieved=NOW + timedelta(hours=2))
        result = assess_fundamentals("SBER", [future], decision_at=NOW)
        self.assertEqual(result.statements_considered, 0)
        self.assertEqual(result.status, "insufficient_fundamental_data")

    def test_metrics_from_different_statements_are_not_combined(self):
        first = statement({
            "revenue": D("100"), "net_income": D("10"),
            "total_assets": D("200"),
        })
        second = statement({
            "equity": D("80"), "total_debt": D("40"),
            "operating_cash_flow": D("12"),
        }, published=NOW - timedelta(days=2), retrieved=NOW)
        result = assess_fundamentals("SBER", [first, second], decision_at=NOW)
        self.assertEqual(result.status, "insufficient_fundamental_data")
        self.assertEqual(len(result.missing_metrics), 3)

    def test_execution_gate_blocks_missing_or_stale_quote_independently(self):
        missing = execution_gate(
            "SBER", quote=None, decision_at=NOW, lot_size=10,
            primary_boardid="TQBR", market_session_open=True)
        self.assertFalse(missing.ready)
        self.assertIn("quote_missing", missing.blocked_reasons)

        stale_quote = MoexQuote(
            "SBER", "TQBR", D("100"), D("99.9"), D("100.1"),
            (NOW - timedelta(minutes=10)).isoformat(), NOW - timedelta(minutes=10))
        stale = execution_gate(
            "SBER", quote=stale_quote, decision_at=NOW, lot_size=10,
            primary_boardid="TQBR", market_session_open=True)
        self.assertFalse(stale.ready)
        self.assertIn("quote_stale", stale.blocked_reasons)

        wrong_board_quote = MoexQuote(
            "SBER", "TQTF", D("100"), D("99.9"), D("100.1"), NOW.isoformat(), NOW)
        wrong_board = execution_gate(
            "SBER", quote=wrong_board_quote, decision_at=NOW, lot_size=10,
            primary_boardid="TQBR", market_session_open=True)
        self.assertIn("quote_board_mismatch", wrong_board.blocked_reasons)

    def test_closed_market_blocks_execution_but_not_fundamental_assessment(self):
        fundamental = assess_fundamentals("SBER", [statement()], decision_at=NOW)
        gate = execution_gate(
            "SBER", quote=None, decision_at=NOW, lot_size=10,
            primary_boardid="TQBR", market_session_open=False)
        self.assertEqual(fundamental.status, "ready_for_fundamental_scoring")
        self.assertIn("market_session_closed", gate.blocked_reasons)


if __name__ == "__main__":
    unittest.main()
