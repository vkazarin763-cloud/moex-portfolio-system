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
            with patch.object(sys, "argv", [
                "signal_hub", "collect-bcs-research",
                "--limit", "7", "--archive", archive_path,
            ]), patch.object(cli, "Ledger") as ledger_factory, redirect_stdout(output):
                cli.main()

            ledger_factory.assert_not_called()
            payload = json.loads(output.getvalue())
            self.assertEqual(payload["ideas_saved"], 2)
            self.assertEqual(payload["archive"], archive_path)
            self.assertTrue(Path(archive_path).exists())


if __name__ == "__main__":
    unittest.main()
