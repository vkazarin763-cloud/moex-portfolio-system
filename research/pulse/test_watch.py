import unittest
from .watch import SYMBOLS, MSK, datetime, date, H, session, advance, report


class Watch(unittest.TestCase):
    def setUp(self):
        self.t = datetime(2026, 12, 21, 10, tzinfo=MSK)
        self.data = {
            s: {self.t + i * H: (100, 200000) for i in range(8)} for s in SYMBOLS
        }
        for a in self.data.values():
            a[self.t - 65 * H] = (100, 200000)
            for day in (3, 4, 5, 6, 7):
                a[self.t + H - 24 * day * H] = (100, 200000)
        self.data["SBER"][self.t] = (102, 200000)
        self.data["GAZPF"][self.t + H] = (101, 500000)
        self.data["GAZPF"][self.t + 2 * H] = (102, 200000)
        self.seen = {s: self.t.isoformat() for s in SYMBOLS}

    def run_to(self, state, h):
        advance(state, self.data, self.t + h * H, self.seen, True)

    def test_calendar(self):
        self.assertEqual(
            [d for d in range(21, 32) if session(date(2026, 12, d))],
            [21, 22, 23, 24, 25, 28, 29, 30],
        )
        self.assertEqual([d for d in range(1, 8) if session(date(2027, 1, d))], [4, 5])

    def test_sequence(self):
        state = dict(day="test", kind="TEST", status="FINAL", cut="test")
        for i in range(1, 9):
            self.run_to(state, i)
        rows = {r["mode"]: r for r in state["signals"].values()}
        self.assertEqual(rows["gap_up"]["status"], "closed")
        self.assertEqual(rows["gap_short"]["net"], -28.8)
        self.assertEqual(rows["short_GAZPF"]["net"], 189.9)
        self.assertEqual(rows["gap_up"]["entry"]["commission"], 6)
        snapshot = repr(state)
        self.run_to(state, 8)
        self.assertEqual(snapshot, repr(state))
        self.assertIn("189.90", report(state))

    def test_late(self):
        state = {}
        self.run_to(state, 8)
        self.assertTrue(state["signals"])
        self.assertTrue(all(r["status"] == "late" for r in state["signals"].values()))

    def test_missing(self):
        del self.data["GAZP"][self.t]
        state = {}
        self.run_to(state, 1)
        self.assertFalse(state["checked"])

    def test_roundtrip(self):
        import json, os, tempfile
        from pathlib import Path
        from unittest.mock import patch
        from contextlib import chdir
        from .watch import main

        def fake(cut, include_news, received, symbols):
            received.update(self.seen)
            return {
                s: {self.t - i * H: (100, 200000) for i in range(50)} for s in symbols
            }, set()

        with tempfile.TemporaryDirectory() as d, chdir(d), patch.dict(
            os.environ, PULSE_TEST="11"
        ), patch("research.pulse.watch.load", fake):
            with self.assertRaises(SystemExit):
                main()
            Path("snapshot").rename("previous")
            with self.assertRaises(SystemExit):
                main()
            self.assertEqual(
                len(json.loads(Path("snapshot/state.json").read_text())["history"]), 2
            )
