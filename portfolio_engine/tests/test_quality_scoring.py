import unittest
from datetime import datetime, timezone
from decimal import Decimal as D

from portfolio_engine.fundamentals.quality_scoring import score_fundamental_quality
from portfolio_engine.fundamentals.statements import FinancialStatement

NOW = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)


def annual(year, *, revenue, income, assets, equity, debt, cash):
    return FinancialStatement(
        issuer_id="7736050003", instrument="GAZP", statement_type="IFRS",
        period_start=datetime(year, 1, 1, tzinfo=timezone.utc),
        period_end=datetime(year + 1, 1, 1, tzinfo=timezone.utc),
        published_at=datetime(year + 1, 3, 1, tzinfo=timezone.utc),
        retrieved_at=datetime(year + 1, 3, 2, tzinfo=timezone.utc),
        currency="RUB", unit="million",
        metrics={
            "revenue": D(revenue), "net_income": D(income),
            "total_assets": D(assets), "equity": D(equity),
            "total_debt": D(debt), "operating_cash_flow": D(cash),
        },
        source_url=f"https://www.disclosure.ru/report-{year}.xlsx",
        source_hash=("a" if year == 2024 else "b") * 64,
    )


class FundamentalQualityScoringTests(unittest.TestCase):
    def test_scores_growth_profitability_and_balance_sheet_without_quotes(self):
        statements = (
            annual(2024, revenue="100", income="8", assets="200", equity="80", debt="40", cash="7"),
            annual(2025, revenue="120", income="18", assets="230", equity="100", debt="35", cash="22"),
        )
        result = score_fundamental_quality("GAZP", statements, decision_at=NOW)
        self.assertEqual(result.status, "scored")
        self.assertEqual(result.revenue_growth, D("20.00"))
        self.assertEqual(result.net_margin, D("15.00"))
        self.assertEqual(result.debt_to_equity, D("0.3500"))
        self.assertGreater(result.score, D("70"))
        self.assertIn("not_fair_value", result.reasons[0])

    def test_requires_two_adjacent_periods_with_matching_basis_and_units(self):
        only_one = annual(2025, revenue="120", income="18", assets="230", equity="100", debt="35", cash="22")
        result = score_fundamental_quality("GAZP", [only_one], decision_at=NOW)
        self.assertEqual(result.status, "insufficient_two_adjacent_annual_statements")
        self.assertIsNone(result.score)

    def test_two_adjacent_quarters_do_not_count_as_two_annual_reports(self):
        def quarter(start, end, published):
            return FinancialStatement(
                issuer_id="7736050003", instrument="GAZP", statement_type="IFRS",
                period_start=start, period_end=end, published_at=published,
                retrieved_at=published, currency="RUB", unit="million",
                metrics={
                    "revenue": D("100"), "net_income": D("10"),
                    "total_assets": D("200"), "equity": D("80"),
                    "total_debt": D("40"), "operating_cash_flow": D("12"),
                },
                source_url="https://www.disclosure.ru/quarter.xlsx",
                source_hash="d" * 64,
            )
        first = quarter(datetime(2025, 1, 1, tzinfo=timezone.utc),
                        datetime(2025, 4, 1, tzinfo=timezone.utc),
                        datetime(2025, 5, 1, tzinfo=timezone.utc))
        second = quarter(datetime(2025, 4, 1, tzinfo=timezone.utc),
                         datetime(2025, 7, 1, tzinfo=timezone.utc),
                         datetime(2025, 8, 1, tzinfo=timezone.utc))
        result = score_fundamental_quality("GAZP", [first, second], decision_at=NOW)
        self.assertEqual(result.status, "insufficient_two_adjacent_annual_statements")

    def test_rejects_non_positive_financial_denominators(self):
        previous = annual(2024, revenue="100", income="8", assets="200", equity="80", debt="40", cash="7")
        current = annual(2025, revenue="120", income="18", assets="230", equity="0", debt="35", cash="22")
        result = score_fundamental_quality("GAZP", [previous, current], decision_at=NOW)
        self.assertEqual(result.status, "invalid_financial_denominator")
        self.assertIsNone(result.score)


if __name__ == "__main__":
    unittest.main()
