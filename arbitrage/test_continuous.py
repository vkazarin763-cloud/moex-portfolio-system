import json
import tempfile
import unittest
from pathlib import Path
from arbitrage.continuous import recover, atomic_json


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.folder = self.root / "vps-stream-test"
        self.forward = self.folder / "forward"
        self.forward.mkdir(parents=True)
        self.report = dict(run=self.folder.name, trade_enabled=False,
                           status="error", models={"pair": {"tickets": [
                               dict(state="closed", reason="delayed_exit"),
                               dict(state="unresolved", reason="window_end")]}})

    def test_interrupted(self):
        atomic_json(self.forward / "checkpoint.json",
                    dict(version=1, report=self.report))
        recover(self.root)
        final = self.forward / "report.json"
        report = json.loads(final.read_text())
        self.assertEqual(report["status"], "interrupted")
        tickets = report["models"]["pair"]["tickets"]
        self.assertEqual(tickets[0]["reason"], "delayed_exit")
        self.assertEqual(tickets[1]["reason"], "process_interrupted")
        self.assertTrue((self.folder / ".ready").exists())
        before = final.read_bytes()
        recover(self.root)
        self.assertEqual(final.read_bytes(), before)

    def test_existing_final(self):
        final = self.forward / "report.json"
        atomic_json(final, self.report)
        before = final.read_bytes()
        recover(self.root)
        self.assertEqual(final.read_bytes(), before)
        self.assertTrue((self.folder / ".ready").exists())

    def test_no_checkpoint(self):
        recover(self.root)
        self.assertFalse((self.folder / ".ready").exists())

    def test_reject_trade_enabled(self):
        self.report["trade_enabled"] = True
        atomic_json(self.forward / "checkpoint.json",
                    dict(version=1, report=self.report))
        with self.assertRaises(ValueError):
            recover(self.root)
        self.assertFalse((self.folder / ".ready").exists())


if __name__ == "__main__":
    unittest.main()
