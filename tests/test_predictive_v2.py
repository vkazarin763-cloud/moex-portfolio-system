import json
import sys
import unittest
from copy import deepcopy
from pathlib import Path

from portfolio_engine.fundamentals import predictive_v2 as v
from portfolio_engine.fundamentals import predictive_inputs as feed
from portfolio_engine.fundamentals.forecast_registry import digest, parse_clock, strict_json


def sample(record):
    f = record["forecasts"][0]
    actual = dict(forecast_id=f["forecast_id"], target=f["target"], revision=0,
                  published_at="2027-11-15T11:00:00Z", observed_at="2027-11-16T12:00:00Z",
                  url="https://www.e-disclosure.ru/synthetic-example", locator="fixture",
                  source_sha256="a"*64, value="1010")
    marks = dict(synthetic=True, series="MCFTR", start_at=v.ASOF, at=v.END, observed=v.END,
                 index_start="100", index_end="102", asset_with_distributions_kopecks="11000")
    return dict(vintage=record["vintage"], synthetic=True, actuals=[actual], marks=marks)


class Evidence(unittest.TestCase):
    def setUp(self):
        self.rows = feed.observations()

    def test_scope(self):
        self.assertEqual(len(self.rows), 10)
        self.assertEqual(len(set(r["url"] for r in self.rows)), 6)
        forecasts, missing = feed.project(self.rows)
        self.assertEqual(len(forecasts), 4)
        self.assertFalse(missing)
        for f in forecasts:
            self.assertIsNone(f["market_expectation"])
            self.assertEqual(f["target"]["period_end"], "2027-09-30")
        self.assertEqual(feed.number(forecasts[0]["scenarios"]["base"]), feed.number("1013.778"))
        self.assertIsNone(feed.context()["spot_fx"])

    def test_missing(self):
        data = [r for r in self.rows if r["metric"] != "hydrocarbons_yoy"]
        forecasts, missing = feed.project(data)
        self.assertEqual((len(forecasts), missing), (3, ["NVTK"]))
        self.assertEqual(v.portfolio([], v.fixture())["turnover_bp"], 0)

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            feed.project(self.rows + self.rows[:1])
        with self.assertRaises(ValueError):
            strict_json('{"value":1,"value":2}')

    def test_future_and_restatement(self):
        for key, value in [("observed", v.END), ("published", "2027-01-01"),
                           ("revision", 1), ("currency", "USD"), ("scope", "parent")]:
            row = dict(self.rows[0], **{key: value})
            row.pop("evidence_id")
            with self.assertRaises(ValueError):
                feed.project([dict(row, evidence_id=digest(row))])


class Forward(unittest.TestCase):
    def setUp(self):
        self.r = v.freeze(True)
        self.b = sample(self.r)
        self.end = parse_clock(v.END)

    def test_limits(self):
        for change, reason in [
            (dict(quote_at=v.END), "quote_time"),
            (dict(quote_at="2026-12-25T23:00:00Z"), "quote_time"),
            (dict(initial_bp=0, tilt_bp=-50), "unknown_borrow"),
            (dict(tilt_bp=51), "risk"), (dict(initial_bp=990), "risk"),
            (dict(fee_bp=-1), "cost_limit"), (dict(model=None), "model"),
        ]:
            p = v.portfolio(self.r["forecasts"], dict(v.fixture(), **change))
            self.assertIn(reason, p["blockers"])
            self.assertEqual(p["shadow_bp"], p["control_bp"])
        self.assertEqual(v.freeze()["portfolio"]["turnover_bp"], 0)

    def test_copy_and_tamper(self):
        self.assertEqual(len(v.unique([self.r, deepcopy(self.r)])), 1)
        self.r["forecasts"][0]["scenarios"]["base"] = "1010"
        with self.assertRaises(ValueError):
            v.evaluate(self.r, self.b, self.end)

    def test_forward(self):
        original = digest(self.r)
        result = v.evaluate(self.r, self.b, self.end)
        row, = result["scores"].values()
        self.assertEqual(feed.number(row["absolute_error"]), feed.number("3.778"))
        self.assertEqual(feed.number(row["flat_error"]), feed.number("16.1"))
        p = result["portfolio"]
        self.assertEqual(feed.number(p["vs_control_bp"]), feed.number("4.95"))
        self.assertEqual(feed.number(p["passive_bp"]), 200)
        self.assertEqual(digest(self.r), original)

    def test_match(self):
        for k, value in [("scope", "solo"), ("currency", "USD"), ("unit", "tonnes"),
                         ("period_start", "2027-04-01")]:
            bundle = deepcopy(self.b)
            bundle["actuals"][0]["target"][k] = value
            with self.assertRaises(ValueError):
                v.evaluate(self.r, bundle, self.end)

    def test_late_and_revised(self):
        for k, value in [("observed_at", "2028-01-01T00:00:00Z"),
                         ("published_at", v.ASOF), ("revision", 1)]:
            bundle = deepcopy(self.b)
            bundle["actuals"][0][k] = value
            with self.assertRaises(ValueError):
                v.evaluate(self.r, bundle, self.end)
        self.b["actuals"] *= 2
        with self.assertRaises(ValueError):
            v.evaluate(self.r, self.b, self.end)

    def test_passive_cash_protocol(self):
        # Constructed closes, never exported into the public experiment.
        p = v.freeze()["portfolio"]
        m = dict(synthetic=False, at=v.END, observed=v.END, series="MCFTR",
                 start_at=v.ASOF, index_start="100", index_end="105")
        for key, year in [("index_start", 2026), ("index_end", 2027)]:
            m[key+"_source"] = dict(url="https://iss.moex.com/MCFTR",
                                    close_at=f"{year}-12-24T16:00:00Z",
                                    published_at=f"{year}-12-24T17:00:00Z", source_sha256="a"*64)
        self.assertEqual(feed.number(v.benchmark(p, m, self.end)["vs_passive_bp"]), -500)
        m["index_start_source"]["published_at"] = v.END
        with self.assertRaises(ValueError):
            v.benchmark(p, m, self.end)

    def test_public_pin(self):
        self.assertEqual(v.freeze()["vintage"], v.PIN)

    def test_modes(self):
        with self.assertRaises(ValueError):
            v.evaluate(v.freeze(), self.b, self.end)
        self.b["marks"]["observed"] = v.ASOF
        with self.assertRaises(ValueError):
            v.evaluate(self.r, self.b, self.end)


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(json.dumps(sample(v.freeze(True))))
