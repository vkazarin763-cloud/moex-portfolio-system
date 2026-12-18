import unittest
from datetime import datetime, timezone
from decimal import Decimal as D

from portfolio_engine.fundamentals.statements import FinancialStatement


UTC = timezone.utc


class FinancialStatementTests(unittest.TestCase):
    def make_statement(self, **overrides):
        values = dict(
            issuer_id="123", instrument="SBER", statement_type="IFRS",
            period_start=datetime(2025, 1, 1, tzinfo=UTC),
            period_end=datetime(2025, 12, 31, tzinfo=UTC),
            published_at=datetime(2026, 3, 1, tzinfo=UTC),
            retrieved_at=datetime(2026, 3, 2, tzinfo=UTC),
            currency="RUB", unit="million",
            metrics={"revenue": D("1000"), "net_income": D("120")},
            source_url="https://issuer.example/report.pdf", source_hash="sha256:abc",
        )
        values.update(overrides)
        return FinancialStatement(**values)

    def test_statement_is_unavailable_before_publication(self):
        statement = self.make_statement()
        self.assertFalse(statement.eligible_at(datetime(2026, 2, 28, tzinfo=UTC)))
        self.assertTrue(statement.eligible_at(datetime(2026, 3, 1, tzinfo=UTC)))

    def test_retrieval_after_decision_is_not_available(self):
        statement = self.make_statement()
        self.assertFalse(statement.eligible_at(datetime(2026, 3, 1, 12, tzinfo=UTC)))

    def test_naive_timestamp_is_rejected(self):
        with self.assertRaises(ValueError):
            self.make_statement(published_at=datetime(2026, 3, 1))

    def test_metric_values_must_be_decimal(self):
        with self.assertRaises(ValueError):
            self.make_statement(metrics={"revenue": 1000})


if __name__ == "__main__":
    unittest.main()
