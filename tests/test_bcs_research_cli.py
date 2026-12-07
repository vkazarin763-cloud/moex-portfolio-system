import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from signal_hub import cli


class BCSResearchCliTests(unittest.TestCase):
    def test_command_creates_isolated_archive_without_opening_signal_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive_path = str(Path(tmp) / "source_research.sqlite3")
            output = io.StringIO()

            def fake_collect(archive, url, limit):
                return {
                    "ideas_saved": 2,
                    "archive": str(archive.path),
                    "url": url,
                    "limit": limit,
                }

            with patch.object(sys, "argv", [
                "signal_hub", "collect-bcs-research",
                "--limit", "7", "--archive", archive_path,
            ]), patch.object(cli, "Ledger") as ledger_factory, \
               patch.object(cli, "collect_bcs_research", side_effect=fake_collect), \
               redirect_stdout(output):
                cli.main()

            ledger_factory.assert_not_called()
            payload = json.loads(output.getvalue())
            self.assertEqual(payload["ideas_saved"], 2)
            self.assertEqual(payload["archive"], archive_path)
            self.assertEqual(payload["limit"], 7)
            self.assertTrue(Path(archive_path).exists())


if __name__ == "__main__":
    unittest.main()
