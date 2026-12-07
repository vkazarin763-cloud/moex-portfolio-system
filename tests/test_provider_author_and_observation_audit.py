import unittest
from unittest.mock import patch

from signal_hub.sources import collect_page
from scripts.audit_provider_identity import duplicate_copy_stats


SMARTLAB_HTML = """
<html><body>
<h3 class="feed title bluid_123"><div class="inside">
  <span class="user">10:15</span>
  <a href="https://smart-lab.ru/blog/123456.php">SBER LONG breakout target 300</a>
  <span class="user"> ← </span>
  <a class="user" href="https://smart-lab.ru/profile/TraderAlpha/">TraderAlpha</a>
</div></h3>
<h3 class="feed title bluid_456"><div class="inside">
  <span class="user">10:20</span>
  <a href="https://smart-lab.ru/blog/123457.php">GAZP SHORT reversal target 120</a>
  <span class="user"> ← </span>
  <a class="user" href="https://smart-lab.ru/profile/TraderBeta/">TraderBeta</a>
</div></h3>
</body></html>
"""

TRADINGVIEW_HTML = """
<html><body>
<article class="card-exterior ideaCard">
  <a href="https://www.tradingview.com/chart/SBER/abc-SBER-Bullish/">SBER bullish long setup with upside target</a>
  <a href="https://www.tradingview.com/symbols/RUS-SBER/" title="RUS:SBER">SBER</a>
  <address class="cardAuthorWrap-Wkz3f1eu" data-qa-id="ui-lib-card-link-author">
    <a href="https://www.tradingview.com/u/alpha_trader/" class="cardAuthorLink">
      <span>by alpha_trader</span>
    </a>
  </address>
</article>
</body></html>
"""


class ProviderAuthorExtractionTests(unittest.TestCase):
    def _response(self, html):
        class Response:
            text = html
            def raise_for_status(self):
                pass
        return Response()

    def test_smartlab_extracts_each_feed_row_author(self):
        with patch("signal_hub.sources.requests.get", return_value=self._response(SMARTLAB_HTML)):
            items = collect_page("smart-lab", "https://smart-lab.ru/allsignals/list/")
        self.assertEqual(len(items), 2)
        self.assertEqual([item["author"] for item in items], ["TraderAlpha", "TraderBeta"])

    def test_tradingview_extracts_profile_username_from_current_card_markup(self):
        with patch("signal_hub.sources.requests.get", return_value=self._response(TRADINGVIEW_HTML)):
            items = collect_page("tradingview", "https://www.tradingview.com/markets/stocks-russia/ideas/")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["author"], "alpha_trader")


class ObservationCopyAuditTests(unittest.TestCase):
    def test_exact_observation_copy_across_providers_within_ten_minutes(self):
        rows = [
            {
                "instrument": "SBER@MISX", "direction": "LONG",
                "content_fingerprint": "same-hash", "provider_id": "smart-lab:author:a",
                "last_seen_at": "2026-12-07T10:00:00+00:00",
            },
            {
                "instrument": "SBER@MISX", "direction": "LONG",
                "content_fingerprint": "same-hash", "provider_id": "telegram:channel_b",
                "last_seen_at": "2026-12-07T10:07:00+00:00",
            },
        ]
        result = duplicate_copy_stats(rows, "last_seen_at")
        self.assertEqual(result["exact_copy_fingerprints_shared_across_providers"], 1)
        self.assertEqual(result["cross_provider_matching_pairs_within_10m"], 1)

    def test_observation_copy_outside_window_or_different_direction_is_not_counted(self):
        rows = [
            {
                "instrument": "SBER@MISX", "direction": "LONG",
                "content_fingerprint": "same-hash", "provider_id": "smart-lab:author:a",
                "last_seen_at": "2026-12-07T10:00:00+00:00",
            },
            {
                "instrument": "SBER@MISX", "direction": "LONG",
                "content_fingerprint": "same-hash", "provider_id": "telegram:channel_b",
                "last_seen_at": "2026-12-07T10:11:00+00:00",
            },
            {
                "instrument": "SBER@MISX", "direction": "SHORT",
                "content_fingerprint": "same-hash", "provider_id": "tv:author:c",
                "last_seen_at": "2026-12-07T10:02:00+00:00",
            },
        ]
        result = duplicate_copy_stats(rows, "last_seen_at")
        self.assertEqual(result["exact_copy_fingerprints_shared_across_providers"], 0)
        self.assertEqual(result["cross_provider_matching_pairs_within_10m"], 0)


if __name__ == "__main__":
    unittest.main()
