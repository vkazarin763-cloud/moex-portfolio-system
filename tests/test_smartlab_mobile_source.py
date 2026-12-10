import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from signal_hub.sources import collect_page, _smartlab_mobile_published_at, _smartlab_direction, _tradingview_detail_text


SMARTLAB_MOBILE_HTML = """
<html><body>
<div class="news-feed__list js-news-feed-list feed">
  <div class="main__post-card" tid="1385542">
    <section class="post-card">
      <div class="post-card__header">
        <a href="https://smart-lab.ru/profile/TraderOne/" class="post-card__photo-wrap">
          <img alt="TraderOne"/>
        </a>
        <span class="post-card__name">
          <a href="https://smart-lab.ru/profile/TraderOne/" class="post-card__name-link">TraderOne</a>
        </span>
        <span class="post-card__date">Сегодня в 18:14</span>
      </div>
      <div class="post-card__body">
        <h3 class="post-card__title">Сбер: часовой Gartley</h3>
        <div class="post-card__text">Вход в лонг по SBER, стоп 275, цель 290.</div>
        <a href="https://smart-lab.ru/mobile/topic/1385542/" class="post-card__link"></a>
      </div>
    </section>
  </div>
</div>
</body></html>
"""


class SmartLabMobileSourceTests(unittest.TestCase):
    def test_mobile_card_preserves_ticker_direction_author_url_and_timestamp(self):
        class Response:
            text = SMARTLAB_MOBILE_HTML

            def raise_for_status(self):
                pass

        with patch("signal_hub.sources.requests.get", return_value=Response()):
            items = collect_page(
                "smart-lab",
                "https://smart-lab.ru/mobile/allsignals/?lenta=1",
            )

        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item["instrument"], "SBER@MISX")
        self.assertEqual(item["direction"], "LONG")
        self.assertEqual(item["author"], "TraderOne")
        self.assertEqual(item["source_url"], "https://smart-lab.ru/mobile/topic/1385542/")
        self.assertIsNotNone(item["published_at"])

    def test_mobile_feed_collects_multiple_cards_and_parses_directional_pattern(self):
        second_card = """
        <div class="main__post-card" tid="1385535">
          <section class="post-card">
            <div class="post-card__header">
              <a class="post-card__name-link" href="/profile/Broker923/">Broker923</a>
              <span class="post-card__date">Сегодня в 18:06</span>
            </div>
            <div class="post-card__body">
              <h3 class="post-card__title">Газпром</h3>
              <div class="post-card__text">#GAZP: сформировался сценарий на рост. Цель 98.</div>
              <a class="post-card__link" href="/mobile/topic/1385535/"></a>
            </div>
          </section>
        </div>
        """
        html = SMARTLAB_MOBILE_HTML.replace("</body>", second_card + "</body>")

        class Response:
            text = html

            def raise_for_status(self):
                pass

        with patch("signal_hub.sources.requests.get", return_value=Response()):
            items = collect_page(
                "smart-lab",
                "https://smart-lab.ru/mobile/allsignals/?lenta=1",
            )

        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["instrument"], "SBER@MISX")
        self.assertEqual(items[0]["direction"], "LONG")
        self.assertEqual(items[1]["instrument"], "GAZP@MISX")
        self.assertEqual(items[1]["direction"], "LONG")
        self.assertEqual(items[1]["source_url"], "https://smart-lab.ru/mobile/topic/1385535/")
        self.assertTrue(all(item["published_at"] for item in items))

    def test_today_and_yesterday_are_parsed_in_moscow_timezone(self):
        moscow = ZoneInfo("Europe/Moscow")
        now = datetime(2026, 12, 9, 20, 0, tzinfo=moscow)

        today = _smartlab_mobile_published_at("Сегодня в 18:14", now)
        yesterday = _smartlab_mobile_published_at("Вчера в 18:14", now)

        self.assertEqual(today, "2026-12-09T15:14:00+00:00")
        self.assertEqual(yesterday, "2026-12-08T15:14:00+00:00")

    def test_abbreviated_russian_month_and_numeric_date_are_parsed(self):
        moscow = ZoneInfo("Europe/Moscow")
        now = datetime(2026, 12, 9, 20, 0, tzinfo=moscow)

        abbreviated = _smartlab_mobile_published_at("9 дек в 18:14", now)
        numeric = _smartlab_mobile_published_at("09.12.2026 в 18:14", now)

        self.assertEqual(abbreviated, "2026-12-09T15:14:00+00:00")
        self.assertEqual(numeric, "2026-12-09T15:14:00+00:00")

    def test_live_card_without_expected_body_wrapper_recovers_visible_timestamp(self):
        html = """
        <div class="main__post-card" tid="1386001">
          <section class="post-card">
            <div class="post-card__header">
              <a class="post-card__name-link" href="/profile/TraderTwo/">TraderTwo</a>
              <span class="post-card__date">Сегодня в 05:30</span>
            </div>
            <div class="post-card__content">
              <h3>Было ли дно в Сбере 8 декабря?</h3>
              <p>Наблюдаю за уровнем поддержки.</p>
              <a href="/mobile/topic/1386001/"></a>
            </div>
          </section>
        </div>
        """

        class Response:
            text = html

            def raise_for_status(self):
                pass

        expected = _smartlab_mobile_published_at("Сегодня в 05:30")
        with patch("signal_hub.sources.requests.get", return_value=Response()):
            items = collect_page(
                "smart-lab",
                "https://smart-lab.ru/mobile/allsignals/?lenta=1",
            )

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["published_at"], expected)

    def test_short_feed_card_fetches_full_public_topic_before_parsing(self):
        feed = """
        <div class="main__post-card" tid="1387001">
          <div class="post-card__header">
            <a class="post-card__name-link" href="/profile/TraderThree/">TraderThree</a>
            <span class="post-card__date">Сегодня в 09:15</span>
          </div>
          <div class="post-card__body">
            <h3 class="post-card__title">Сбер</h3>
            <div class="post-card__text">Идея по SBER</div>
            <a class="post-card__link" href="/mobile/topic/1387001/"></a>
          </div>
        </div>
        """
        detail = """
        <html><body><div class="topic">
          <div class="content">
            <p>По акциям SBER сформировался медвежий сценарий на часовом графике.</p>
            <p>Рассматриваю вход после закрепления ниже 280 рублей, стоп выше локального максимума 284.</p>
            <p>Первая цель движения находится в районе 272 рублей, риск необходимо оценивать по фактической цене входа.</p>
          </div>
        </div></body></html>
        """

        class Response:
            def __init__(self, text):
                self.text = text

            def raise_for_status(self):
                pass

        def fake_get(url, **kwargs):
            return Response(feed if "allsignals" in url else detail)

        with patch("signal_hub.sources.requests.get", side_effect=fake_get) as mocked:
            items = collect_page(
                "smart-lab",
                "https://smart-lab.ru/mobile/allsignals/?lenta=1",
            )

        self.assertEqual(mocked.call_count, 2)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["instrument"], "SBER@MISX")
        self.assertEqual(items[0]["direction"], "SHORT")
        self.assertIn("Full text fetched", " ".join(items[0]["parse_notes"]))

    def test_smartlab_detail_text_extracts_public_topic_body_not_navigation(self):
        from signal_hub.sources import _smartlab_detail_text

        html = """
        <html><body>
          <nav>Главная Новости Рынок</nav>
          <div class="topic">
            <h1 class="title">Сбер: сценарий</h1>
            <div class="content">
              <p>На часовом графике сформировалась модель на снижение.</p>
              <p>Вход после пробоя 280, стоп выше 284, цель 272.</p>
            </div>
          </div>
        </body></html>
        """
        text = _smartlab_detail_text(html)
        self.assertIn("модель на снижение", text)
        self.assertIn("цель 272", text)
        self.assertNotIn("Главная Новости", text)

    def test_unknown_relative_timestamp_is_not_guessed(self):
        self.assertIsNone(_smartlab_mobile_published_at("давно"))

    def test_smartlab_direction_fallback_accepts_live_phrases_but_rejects_conflicts(self):
        self.assertEqual(_smartlab_direction("Тренд long, ожидаю откат"), "LONG")
        self.assertEqual(_smartlab_direction("ТВ в шорт с текущих"), "SHORT")
        self.assertEqual(_smartlab_direction("Gartley на снижение"), "SHORT")
        self.assertIsNone(_smartlab_direction("Лонг и шорт одновременно"))
        self.assertEqual(_smartlab_direction("Лонговый сценарий по SBER"), "LONG")
        self.assertEqual(_smartlab_direction("Медвежий тренд по GAZP"), "SHORT")
        self.assertEqual(_smartlab_direction("Докупаю акции после пробоя вверх"), "LONG")
        self.assertEqual(_smartlab_direction("Шортовый сетап от сопротивления"), "SHORT")



    def test_live_style_smartlab_card_parses_direction_and_relative_time(self):
        html = """
        <div class="news-feed__list js-news-feed-list feed">
          <div class="main__post-card bluid_241047" tid="1385542">
            <section class="post-card">
              <div class="post-card__header">
                <div class="post-card__info">
                  <span class="post-card__name"><a class="post-card__name-link"
                    href="/profile/TradingSilence/">TradingSilence</a></span>
                  <span class="post-card__date">Сегодня в 18:14</span>
                </div>
              </div>
              <div class="post-card__body">
                <h3 class="post-card__title">Сбер: часовой Gartley после подъёма</h3>
                <div class="post-card__text">На часовом графике акции Сбера появился
                  Gartley на снижение. Первая цель модели — около 279,66 рубля.</div>
                <a href="/mobile/topic/1385542/" class="post-card__link"></a>
              </div>
            </section>
          </div>
        </div>
        """

        class Response:
            text = html

            def raise_for_status(self):
                pass

        expected_published_at = _smartlab_mobile_published_at("Сегодня в 18:14")
        with patch("signal_hub.sources.requests.get", return_value=Response()):
            items = collect_page(
                "smart-lab",
                "https://smart-lab.ru/mobile/allsignals/?lenta=1",
            )

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["instrument"], "SBER@MISX")
        self.assertEqual(items[0]["direction"], "SHORT")
        self.assertEqual(items[0]["published_at"], expected_published_at)
        self.assertEqual(items[0]["source_url"], "https://smart-lab.ru/mobile/topic/1385542/")


    def test_tradingview_detail_text_extracts_public_idea_body(self):
        html = """<html><body><nav>Markets Ideas News</nav><main><div class="articleContent"><p>По SBER рассматриваю шорт после закрепления ниже 280 рублей.</p><p>Стоп выше 284, первая цель 272, вторая цель 268.</p></div></main></body></html>"""
        text = _tradingview_detail_text(html)
        self.assertIn("рассматриваю шорт", text)
        self.assertIn("вторая цель 268", text)
        self.assertNotIn("Markets Ideas", text)

    def test_short_tradingview_card_fetches_full_idea_page(self):
        feed = """<article><a href="/u/TraderOne/">TraderOne</a><a href="/chart/SBER/abc123-short-setup/">SBER short setup</a><p>Сценарий по Сберу</p></article>"""
        detail = """<html><body><main><div class="articleContent"><p>По SBER рассматриваю шорт после закрепления ниже 280 рублей.</p><p>Стоп выше 284, первая цель 272, вторая цель 268. Сценарий отменяется при возврате выше уровня.</p></div></main></body></html>"""
        class Response:
            def __init__(self, text): self.text = text
            def raise_for_status(self): pass
        def fake_get(url, **kwargs):
            return Response(feed if "/markets/" in url else detail)
        with patch("signal_hub.sources.requests.get", side_effect=fake_get) as mocked:
            items = collect_page("tradingview", "https://www.tradingview.com/markets/stocks-russia/ideas/")
        self.assertEqual(mocked.call_count, 2)
        self.assertEqual(len(items), 1)
        self.assertIn("рассматриваю шорт", items[0]["raw_text"].lower())

if __name__ == "__main__":
    unittest.main()
