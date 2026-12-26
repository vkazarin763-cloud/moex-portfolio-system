import unittest

from portfolio_engine.paper.anticipatory import AS_OF, MEETING, decide, settle, synthetic, deduplicate_decisions


class Experiment(unittest.TestCase):
    def test_calendar_and_gap(self):
        s = synthetic()
        s["consensus_bp"] = None
        r = decide(None, s)
        self.assertIsNone(r["surprise_bp"])
        self.assertEqual(r["shadow"], r["control"])
        self.assertEqual([x["trigger"] for x in r["calendar"]], [False, True, True])
        self.assertEqual(r["calendar"][2]["status"], "estimated")

    def test_bad_evidence(self):
        for key, value in [("event", "annual_average"), ("known_at", MEETING),
                           ("known_at", "2026-12-26"), ("source", "")]:
            s = synthetic()
            s["consensus_bp"][key] = value
            with self.assertRaises(ValueError):
                decide(None, s)

    def test_no_second_allocation_or_actual(self):
        for key in ("second_sleeve", "actual"):
            s = synthetic()
            s[key] = 100
            with self.assertRaises(ValueError):
                decide(None, s)

    def test_limits(self):
        s = synthetic()
        s["quote_kopecks"]["known_at"] = "2026-12-26T03:00:00Z"
        self.assertIn("stale_quote", decide(None, s)["blockers"])
        s = synthetic()
        s["exposure_bp"] = 990
        self.assertIn("risk_limit", decide(None, s)["blockers"])
        s = synthetic()
        s["driver_bp"]["value"] = 25
        self.assertEqual(decide(None, s)["shadow"]["delta_bp"], -50)
        s["exposure_bp"] = 0
        self.assertIn("borrow_unknown", decide(None, s)["blockers"])
        s = synthetic()
        s.update(cash_bp=550, gross_bp=9450)
        self.assertIn("cash_after_cost", decide(None, s)["blockers"])

    def test_forward(self):
        r = decide(None, synthetic())
        self.assertEqual(r["shadow"]["delta_bp"], 50)
        mark = "2027-12-26T04:14:00Z"
        o = dict(source="synthetic", decision_sha256=r["decision_sha256"],
                 released_at=MEETING, mark_at=mark, known_at=mark,
                 rate_bp=1375, mark_kopecks=11000)
        with self.assertRaises(ValueError):
            settle(r, o, AS_OF)
        result = settle(r, o, mark)["result"]
        self.assertAlmostEqual(result["excess_nav_bp"], 4.95)
        self.assertEqual(result["error_bp"], 0)
        self.assertIsNone(r["result"])
        r["shadow"]["delta_bp"] = 100
        with self.assertRaises(ValueError):
            settle(r, o, mark)

    def test_cross_file_deduplication(self):
        r = decide(None, synthetic())
        self.assertEqual(len(deduplicate_decisions([r, r])), 1)
        other = synthetic()
        other["driver_bp"]["value"] = -50
        with self.assertRaises(ValueError):
            deduplicate_decisions([r, decide(None, other)])
