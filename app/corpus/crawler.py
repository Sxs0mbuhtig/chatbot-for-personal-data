import asyncio
import logging
import random
from urllib.parse import urlparse

import httpx

logger = logging.getLogger("km_lexicon.crawler")

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4.1 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64; rv:125.0) Gecko/20100101 Firefox/125.0",
]


class DomainRateLimiter:
    """Per-domain polite rate limiter ensuring respectful crawling intervals."""

    def __init__(self, default_delay: float = 2.0):
        self.default_delay = default_delay
        self.last_access: dict[str, float] = {}
        self.locks: dict[str, asyncio.Lock] = {}
        self._global_lock = asyncio.Lock()

    async def _get_lock(self, domain: str) -> asyncio.Lock:
        async with self._global_lock:
            if domain not in self.locks:
                self.locks[domain] = asyncio.Lock()
            return self.locks[domain]

    async def wait(self, domain: str):
        lock = await self._get_lock(domain)
        async with lock:
            now = asyncio.get_event_loop().time()
            elapsed = now - self.last_access.get(domain, 0.0)
            if elapsed < self.default_delay:
                wait_time = self.default_delay - elapsed + random.uniform(0.1, 0.5)
                await asyncio.sleep(wait_time)
            self.last_access[domain] = asyncio.get_event_loop().time()


class AsyncCorpusCrawler:
    """Asynchronous crawler for fetching public Khmer text sources with domain rate-limiting."""

    def __init__(
        self,
        concurrency_limit: int = 5,
        request_delay: float = 2.0,
        timeout: float = 30.0,
    ):
        self.semaphore = asyncio.Semaphore(concurrency_limit)
        self.rate_limiter = DomainRateLimiter(default_delay=request_delay)
        self.timeout = timeout

    async def fetch_page(
        self, client: httpx.AsyncClient, url: str
    ) -> tuple[str, str | None, int]:
        """Fetch a single URL with domain rate-limiting, headers, and error handling."""
        parsed_url = urlparse(url)
        domain = parsed_url.netloc

        if not domain:
            logger.error(f"Invalid URL provided: {url}")
            return url, None, 400

        await self.rate_limiter.wait(domain)

        headers = {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "km,en-US;q=0.9,en;q=0.8",
        }

        async with self.semaphore:
            try:
                logger.info(f"Crawling URL: {url}")
                response = await client.get(
                    url, headers=headers, timeout=self.timeout, follow_redirects=True
                )
                return url, response.text, response.status_code
            except httpx.TimeoutException:
                logger.warning(f"Timeout while fetching {url}")
                return url, None, 408
            except httpx.RequestError as e:
                logger.error(f"Request error for {url}: {e}")
                return url, None, 500
            except (httpx.HTTPError, OSError, ValueError, RuntimeError) as e:
                logger.error(f"Unexpected error fetching {url}: {e}")
                return url, None, 520

    async def crawl_batch(self, urls: list[str]) -> list[tuple[str, str | None, int]]:
        """Crawl a batch of URLs concurrently while respecting domain rate limits."""
        async with httpx.AsyncClient() as client:
            tasks = [self.fetch_page(client, url) for url in urls]
            results = await asyncio.gather(*tasks)
            return list(results)
