import unittest
from unittest.mock import patch

from signal_hub.sources import collect_page


TRADINGVIEW_HTML = """
<html><body>
<article>
  <a href="https://www.tradingview.com/chart/MOEX/abc-Moscow-Exchange-Sell/">Moscow Exchange Sell Side</a>
  <p>Bearish technical setup with downside target and selling pressure.</p>
  <a href="https://www.tradingview.com/symbols/RUS-MOEX/" title="RUS:MOEX">
    <img alt="RUS:MOEX" src="logo.svg"/>
  </a>
  Short
</article>
<article>
  <a href="https://www.tradingview.com/chart/UNKNOWN/def-Unknown-Buy/">Unknown Buy Idea</a>
  <p>Potential buy setup and upside target.</p>
  <a href="https://www.tradingview.com/symbols/RUS-UNKNOWN/" title="RUS:UNKNOWN">
    <img alt="RUS:UNKNOWN" src="logo.svg"/>
  </a>
  Long
</article>
</body></html>
"""


class TradingViewSymbolBadgeTests(unittest.TestCase):
    def test_known_moex_symbol_is_extracted_from_badge_link(self):
        class Response:
            text = TRADINGVIEW_HTML
            def raise_for_status(self):
                pass

        with patch("signal_hub.sources.requests.get", return_value=Response()):
            items = collect_page("tradingview", "https://www.tradingview.com/markets/stocks-russia/ideas/")

        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["instrument"], "MOEX@MISX")
        self.assertEqual(items[0]["direction"], "SHORT")
        self.assertIsNone(items[1]["instrument"])
        self.assertEqual(items[1]["direction"], "LONG")
