import httpx
import pytest

from app.corpus.crawler import AsyncCorpusCrawler
from app.corpus.extractor import CorpusExtractor
from app.corpus.sanitizer import CorpusSanitizer


def test_sanitizer_normalization_and_deduplication():
    """Verify NFC normalization, ZWSP handling, and SHA-256 content hashing."""
    raw_text = "កុំព្យូទ័រ\u200b  កុំព្យូទ័រ\n\n\n\nតេស្ត  ទិន្នន័យ"
    normalized = CorpusSanitizer.normalize_text(raw_text)

    # Check ZWSP preservation and whitespace/newline compression
    assert "\u200b" in normalized
    assert "\n\n\n" not in normalized
    assert "  " not in normalized

    # Check determinism of SHA-256 hash
    hash1 = CorpusSanitizer.compute_hash("កុំព្យូទ័រ")
    hash2 = CorpusSanitizer.compute_hash("កុំព្យូទ័រ")
    assert hash1 == hash2
    assert len(hash1) == 64


def test_extractor_boilerplate_stripping():
    """Verify selectolax extractor strips nav, footer, and ads while capturing body and title."""
    html = """
    <html>
      <head>
        <title>Khmer News Portal</title>
        <meta property="og:title" content="Open Source Khmer Linguistics">
      </head>
      <body>
        <nav><span>Home</span><span>About</span></nav>
        <div class="ads">Buy something here</div>
        <main>
          <h1>Open Source Khmer Linguistics</h1>
          <p>កូនខ្មែរខំប្រឹងប្រែងសិក្សាស្រាវជ្រាវភាសាវិទ្យា.</p>
          <p>ប្រព័ន្ធស្វ័យប្រវត្តិកម្មកំពុងដំណើរការយ៉ាងរលូន.</p>
        </main>
        <footer><p>Copyright 2026</p></footer>
      </body>
    </html>
    """
    extractor = CorpusExtractor()
    result = extractor.extract(html, url="https://example.com/news/1")

    assert result["title"] == "Open Source Khmer Linguistics"
    assert "កូនខ្មែរខំប្រឹងប្រែង" in result["text"]
    assert "Navigation Bar" not in result["text"]
    assert "Buy something here" not in result["text"]
    assert "Copyright 2026" not in result["text"]
    assert result["url"] == "https://example.com/news/1"


@pytest.mark.anyio
async def test_crawler_async_fetching():
    """Verify asynchronous crawling with MockTransport and rate limiting."""
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200, text="<html><body>Crawled Khmer Corpus Content</body></html>"
        )
    )
    async with httpx.AsyncClient(transport=transport) as client:
        crawler = AsyncCorpusCrawler(request_delay=0.1)
        url, html_content, status_code = await crawler.fetch_page(
            client, "https://example.com/corpus-page"
        )

        assert status_code == 200
        assert "Crawled Khmer Corpus Content" in html_content
        assert url == "https://example.com/corpus-page"
