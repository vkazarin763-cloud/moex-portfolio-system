import unittest
from datetime import date

from research.carver_moex.fetch_fx_perpetual_funding import (
    INSTRUMENTS, download_instrument, parse_iss_page,
)


def page(rows, total):
    return {
        "history": {
            "columns": ["BOARDID", "TRADEDATE", "SECID", "SWAPRATE", "SWAPRATE_CURR"],
            "data": rows,
        },
        "history.cursor": {
            "columns": ["INDEX", "TOTAL", "PAGESIZE"],
            "data": [[0, total, 100]],
        },
    }


class Response:
    def __init__(self, data): self.data = data
    def raise_for_status(self): pass
    def json(self): return self.data


class Session:
    def __init__(self, pages): self.pages, self.calls = pages, []
    def get(self, url, *, params, timeout):
        self.calls.append((url, params))
        return Response(self.pages[len(self.calls) - 1])


class FXFundingTests(unittest.TestCase):
    def test_contract_units_are_currency_specific_but_lot_is_1000(self):
        self.assertEqual(INSTRUMENTS["CNYRUBF"], {"face_unit": "CNY", "lot_volume": 1000.0})
        self.assertEqual(INSTRUMENTS["USDRUBF"], {"face_unit": "USD", "lot_volume": 1000.0})

    def test_parser_requires_swaprate_and_cursor(self):
        rows, total = parse_iss_page(page([["RFUD", "2023-11-14", "CNYRUBF", 0.1, 0.2]], 1))
        self.assertEqual(total, 1)
        self.assertEqual(rows[0]["SWAPRATE"], 0.1)
        with self.assertRaisesRegex(ValueError, "missing required columns"):
            parse_iss_page({"history": {"columns": ["TRADEDATE"], "data": []}})

    def test_download_preserves_both_fields_and_uses_swaprate(self):
        rows = [["RFUD", "2023-11-14", "USDRUBF", 0.0334, 0.0334]]
        report = download_instrument("USDRUBF", date(2023, 11, 14), date(2023, 11, 14),
                                     Session([page(rows, 1)]))
        self.assertEqual(report["funding_field_used"], "SWAPRATE")
        self.assertEqual(report["lot_volume"], 1000.0)
        self.assertEqual(report["observations"][0]["swap_rate"], 0.0334)
        self.assertEqual(report["observations"][0]["swap_rate_curr"], 0.0334)

    def test_rejects_duplicate_dates_and_wrong_board(self):
        duplicate = [
            ["RFUD", "2023-11-14", "CNYRUBF", 0.1, None],
            ["RFUD", "2023-11-14", "CNYRUBF", 0.2, None],
        ]
        with self.assertRaisesRegex(ValueError, "duplicated"):
            download_instrument("CNYRUBF", date(2023, 11, 14), date(2023, 11, 15),
                                Session([page(duplicate, 2)]))
        wrong = [["FOO", "2023-11-14", "CNYRUBF", 0.1, None]]
        with self.assertRaisesRegex(ValueError, "unexpected SECID/BOARDID"):
            download_instrument("CNYRUBF", date(2023, 11, 14), date(2023, 11, 15),
                                Session([page(wrong, 1)]))


if __name__ == "__main__":
    unittest.main()
