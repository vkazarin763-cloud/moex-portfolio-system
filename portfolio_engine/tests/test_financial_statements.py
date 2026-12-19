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
            source_url="https://issuer.example/report.pdf", source_hash="a" * 64,
        )
        values.update(overrides)
        return FinancialStatement(**values)

    def test_statement_is_unavailable_before_publication(self):
        statement = self.make_statement()
        self.assertFalse(statement.eligible_at(datetime(2026, 2, 28, tzinfo=UTC)))
        self.assertTrue(statement.eligible_at(datetime(2026, 3, 2, tzinfo=UTC)))

    def test_retrieval_after_decision_is_not_available(self):
        statement = self.make_statement()
        self.assertFalse(statement.eligible_at(datetime(2026, 3, 1, 12, tzinfo=UTC)))

    def test_naive_timestamp_is_rejected(self):
        with self.assertRaises(ValueError):
            self.make_statement(published_at=datetime(2026, 3, 1))

    def test_source_hash_must_be_sha256(self):
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.make_statement(source_hash="sha256:abc")

    def test_non_https_source_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            self.make_statement(source_url="http://issuer.example/report.pdf")

    def test_metrics_are_immutable_after_construction(self):
        metrics = {"revenue": D("1000")}
        statement = self.make_statement(metrics=metrics)
        metrics["revenue"] = D("0")
        self.assertEqual(statement.metrics["revenue"], D("1000"))
        with self.assertRaises(TypeError):
            statement.metrics["revenue"] = D("1")

    def test_non_finite_decimal_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "finite Decimal"):
            self.make_statement(metrics={"revenue": D("NaN")})

    def test_metric_values_must_be_decimal(self):
        with self.assertRaises(ValueError):
            self.make_statement(metrics={"revenue": 1000})


if __name__ == "__main__":
    unittest.main()
