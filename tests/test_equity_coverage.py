import unittest

from signal_hub.fast_collector import FAST_SOURCES, _instrument_class
from signal_hub.parser import parse_signal
from signal_hub.sources import PUBLIC_SOURCES, RESEARCH_ONLY_SOURCES


class EquityCoverageTests(unittest.TestCase):
    def test_previously_missing_equity_tickers_are_recognized(self):
        for ticker in ("MGNT", "MTLRP", "SGZH", "SVAV", "UNAC", "BAZA", "SOFL"):
            with self.subTest(ticker=ticker):
                self.assertEqual(
                    parse_signal("telegram", "u", f"${ticker} LONG").instrument,
                    f"{ticker}@MISX",
                )

    def test_russian_issuer_aliases_resolve_to_equity_tickers(self):
        cases = {
            "Магнит LONG": "MGNT@MISX",
            "Мечел-преф LONG": "MTLRP@MISX",
            "Сегежа SHORT": "SGZH@MISX",
            "Соллерс LONG": "SVAV@MISX",
            "ОАК SHORT": "UNAC@MISX",
            "iБазис LONG": "BAZA@MISX",
            "Софтлайн LONG": "SOFL@MISX",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(parse_signal("telegram", "u", raw).instrument, expected)

    def test_collection_diagnostics_classify_stock_future_and_unresolved(self):
        self.assertEqual(_instrument_class("SBER@MISX"), "stocks")
        self.assertEqual(_instrument_class("SRZ6@FORTS"), "futures")
        self.assertEqual(_instrument_class(None), "unresolved")
        self.assertEqual(_instrument_class("UNKNOWN@OTHER"), "unresolved")

    def test_moexanalyst_is_research_only_not_an_active_signal_feed(self):
        self.assertEqual(
            RESEARCH_ONLY_SOURCES["moexanalyst"],
            ["https://t.me/s/moexanalyst"],
        )
        self.assertNotIn("moexanalyst", PUBLIC_SOURCES)
        self.assertNotIn("moexanalyst", FAST_SOURCES)


if __name__ == "__main__":
    unittest.main()
