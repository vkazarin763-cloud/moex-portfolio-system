import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from research.carver_moex.fetch_imoexf_funding import (
    download_history,
    parse_iss_page,
)


def make_page(rows, total):
    columns = ["BOARDID", "TRADEDATE", "SECID", "SWAPRATE", "SWAPRATE_CURR"]
    return {
        "history": {"columns": columns, "data": rows},
        "history.cursor": {
            "columns": ["INDEX", "TOTAL", "PAGESIZE"],
            "data": [[0, total, 2]],
        },
    }


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, pages):
        self.pages = pages
        self.headers = {}
        self.calls = []

    def get(self, url, *, params, timeout):
        self.calls.append(dict(params))
        return FakeResponse(self.pages[len(self.calls) - 1])


class IMOEXFFundingFetchTests(unittest.TestCase):
    def test_parse_iss_page_requires_swaprate_and_cursor(self):
        page = make_page(
            [["RFUD", "2023-11-14", "IMOEXF", 0.5, None]],
            1,
        )
        rows, total = parse_iss_page(page)
        self.assertEqual(total, 1)
        self.assertEqual(rows[0]["SWAPRATE"], 0.5)

        with self.assertRaisesRegex(ValueError, "missing required columns"):
            parse_iss_page({
                "history": {"columns": ["TRADEDATE", "SECID"], "data": []},
                "history.cursor": {"columns": ["TOTAL"], "data": [[0]]},
            })

    def test_download_history_paginates_and_preserves_both_swaprate_fields(self):
        pages = [
            make_page([
                ["RFUD", "2023-11-14", "IMOEXF", 0.5, None],
                ["RFUD", "2023-11-15", "IMOEXF", -0.25, None],
            ], 3),
            make_page([
                ["RFUD", "2023-11-16", "IMOEXF", 0.0, None],
            ], 3),
        ]
        session = FakeSession(pages)
        with tempfile.TemporaryDirectory() as tmp, patch(
            "research.carver_moex.fetch_imoexf_funding.PAGE_SIZE", 2
        ):
            report = download_history(
                date(2023, 11, 14), date(2023, 11, 16),
                Path(tmp), session=session,
            )
            self.assertEqual(report["rows_received"], 3)
            self.assertEqual(report["unique_dates"], 3)
            self.assertEqual(report["swaprate_non_null"], 3)
            self.assertEqual(report["swaprate_curr_non_null"], 0)
            self.assertEqual(
                [call["start"] for call in session.calls],
                [0, 2],
            )
            self.assertTrue((Path(tmp) / "imoexf-funding-raw.json").exists())
            self.assertTrue((Path(tmp) / "imoexf-funding-audit.json").exists())

    def test_download_rejects_duplicate_dates(self):
        pages = [
            make_page([
                ["RFUD", "2023-11-14", "IMOEXF", 0.5, None],
                ["RFUD", "2023-11-14", "IMOEXF", 0.6, None],
            ], 2),
        ]
        session = FakeSession(pages)
        with tempfile.TemporaryDirectory() as tmp, patch(
            "research.carver_moex.fetch_imoexf_funding.PAGE_SIZE", 2
        ):
            with self.assertRaisesRegex(ValueError, "duplicate trading dates"):
                download_history(
                    date(2023, 11, 14), date(2023, 11, 15),
                    Path(tmp), session=session,
                )


if __name__ == "__main__":
    unittest.main()
