import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

from signal_hub.bcs_research import collect_bcs_research, _published_at
from signal_hub.research_archive import ResearchArchive


class FakeResponse:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        return None


class BCSResearchCollectorTests(unittest.TestCase):
    def test_bcs_articles_are_archived_outside_signal_ledger(self):
        index = """
        <html><body><main><p>Открытая лента торговых рекомендаций БКС Экспресс с публикациями аналитиков и рыночными идеями для инвесторов.</p>
          <a href="/novosti-i-analitika/torgovye-rekomendacii/sber-long">Сбербанк: идея</a>
        </main></body></html>
        """
        article = """
        <html><body><article>
          <h1>Сбербанк LONG среднесрок</h1>
          <time datetime="2026-12-07T10:00:00+03:00"></time>
          <div class="author">Аналитик БКС</div>
          <p>Идея на среднесрочный рост акций Сбербанка.</p>
        </article></body></html>
        """
        with tempfile.TemporaryDirectory() as tmp:
            archive = ResearchArchive(Path(tmp) / "research.sqlite3")
            with patch("signal_hub.bcs_research.requests.get",
                       side_effect=[FakeResponse(index), FakeResponse(article)]):
                result = collect_bcs_research(archive)

            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["ideas_saved"], 1)
            self.assertEqual(result["metadata_only"], 1)
            self.assertFalse(result["scoring_eligible"])
            row = archive.db.execute(
                "SELECT source,instrument,direction,horizon,author FROM research_ideas"
            ).fetchone()
            self.assertEqual(row, (
                "bcs-express-research", "SBER@MISX", "LONG", "medium", "Аналитик БКС"
            ))
            archive.close()

    def test_visible_moscow_publication_date_is_parsed(self):
        soup = BeautifulSoup("<div>19.11.2026 в 15:21</div>", "html.parser")
        self.assertEqual(_published_at(soup), "2026-11-19T12:21:00+00:00")

    def test_index_without_readable_content_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = ResearchArchive(Path(tmp) / "research.sqlite3")
            with patch("signal_hub.bcs_research.requests.get",
                       return_value=FakeResponse("<html><body>JS</body></html>")):
                result = collect_bcs_research(archive)
            self.assertEqual(result["status"], "blocked")
            self.assertEqual(result["ideas_saved"], 0)
            self.assertIn("diagnostics", result)
            self.assertIn("visible_text_chars", result["diagnostics"])
            archive.close()


if __name__ == "__main__":
    unittest.main()
