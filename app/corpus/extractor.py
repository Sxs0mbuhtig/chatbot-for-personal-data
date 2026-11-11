import logging
from typing import Dict, Optional
from selectolax.lexbor import LexborHTMLParser

logger = logging.getLogger("km_lexicon.extractor")

# Common boilerplate and noise selectors to strip from HTML
NOISE_SELECTORS = [
    "nav",
    "footer",
    "header",
    "aside",
    "script",
    "style",
    "iframe",
    "form",
    "noscript",
    ".ads",
    ".advertisement",
    ".sidebar",
    ".comments",
    ".comment-section",
    ".social-share",
    ".related-posts",
    "#comments",
    "#footer",
    "#header",
    "#sidebar",
]


class CorpusExtractor:
    """Extracts clean article text, title, author, and publication date using selectolax Lexbor engine."""

    def __init__(self, noise_selectors: Optional[list[str]] = None):
        self.noise_selectors = noise_selectors or NOISE_SELECTORS

    def extract(self, html_content: str, url: str = "") -> Dict[str, Optional[str]]:
        """Parse HTML, remove noise, and extract article body and metadata."""
        if not html_content:
            return {
                "title": None,
                "author": None,
                "published_date": None,
                "text": None,
                "url": url,
            }

        tree = LexborHTMLParser(html_content)

        # Decompose/remove noise nodes
        for selector in self.noise_selectors:
            for node in tree.css(selector):
                node.decompose()

        # Extract Title
        title = None
        og_title = tree.css_first("meta[property='og:title']")
        if og_title and og_title.attributes.get("content"):
            title = og_title.attributes.get("content").strip()

        if not title:
            title_node = tree.css_first("title")
            if title_node:
                title = title_node.text(strip=True)
            else:
                h1_node = tree.css_first("h1")
                if h1_node:
                    title = h1_node.text(strip=True)

        # Extract Published Date
        published_date = None
        date_meta = (
            tree.css_first("meta[property='article:published_time']")
            or tree.css_first("meta[name='pubdate']")
            or tree.css_first("time")
        )
        if date_meta:
            published_date = (
                date_meta.attributes.get("content")
                or date_meta.attributes.get("datetime")
                or date_meta.text(strip=True)
            )

        # Extract Author
        author = None
        author_meta = (
            tree.css_first("meta[name='author']")
            or tree.css_first("meta[property='article:author']")
        )
        if author_meta and author_meta.attributes.get("content"):
            author = author_meta.attributes.get("content").strip()

        # Extract Main Article Body Text
        body_node = (
            tree.css_first("article")
            or tree.css_first("main")
            or tree.css_first(".post-content")
            or tree.css_first(".entry-content")
            or tree.css_first("body")
        )

        text = ""
        if body_node:
            paragraphs = [p.text(strip=True) for p in body_node.css("p") if p.text(strip=True)]
            if paragraphs:
                text = "\n\n".join(paragraphs)
            else:
                text = body_node.text(separator="\n", strip=True)

        return {
            "title": title,
            "author": author,
            "published_date": published_date,
            "text": text,
            "url": url,
        }
