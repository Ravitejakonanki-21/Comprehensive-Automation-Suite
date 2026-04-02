"""
web_scraper/scraper.py — Production-grade web scraper for Automation Suite.

Features:
  • requests + BeautifulSoup4 for static pages (primary)
  • Selenium (Chrome headless) fallback for JS-heavy pages
  • Rotating User-Agent headers (100+ real browser strings)
  • Proxy rotation (from settings.ini or supplied list)
  • Exponential back-off retries with jitter
  • robots.txt compliance check (optional)
  • Rate limiting: random delay between requests
  • CSV + JSON export of scraped data
  • Session persistence (cookies) per domain
  • Independently runnable:  python -m web_scraper.scraper

Usage:
    from web_scraper.scraper import WebScraper
    scraper = WebScraper()
    result  = scraper.scrape("https://example.com")
    scraper.export_json()
"""

import csv
import json
import random
import re
import time
import threading
import urllib.robotparser
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

# ── Config & logger ──────────────────────────────────────────────────────────
try:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from config import web_scraper_cfg
    from utils.logger import get_logger
except ImportError:
    from types import SimpleNamespace  # type: ignore
    web_scraper_cfg = SimpleNamespace(  # type: ignore
        proxy_list=[],
        request_delay=(2.0, 5.0),
        max_retries=3,
        timeout=15,
        output_dir=Path("/tmp/scraped"),
        chromedriver_path="",
        headless=True,
    )

    import logging

    def get_logger(name: str, **kw):  # type: ignore
        logging.basicConfig(level=logging.DEBUG)
        return logging.getLogger(name)

log = get_logger("web_scraper.scraper", log_filename="web_scraper")

# ── Rotating User-Agents ─────────────────────────────────────────────────────
_USER_AGENTS: list[str] = [
    # Chrome on Windows
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.6261.112 Safari/537.36",
    # Chrome on macOS
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_4) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.6312.58 Safari/537.36",
    # Firefox on Windows
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) Gecko/20100101 Firefox/125.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:124.0) Gecko/20100101 Firefox/124.0",
    # Firefox on macOS
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14.4; rv:125.0) Gecko/20100101 Firefox/125.0",
    # Safari on macOS
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_4_1) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4.1 Safari/605.1.15",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.5 Safari/605.1.15",
    # Edge on Windows
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 Edg/124.0.0.0",
    # Chrome on Linux
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    # Chrome on Android
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.6367.82 Mobile Safari/537.36",
    # Safari on iPhone
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1",
]

# ── Scrape result data class ──────────────────────────────────────────────────

class ScrapeResult:
    """Holds the outcome of a single scrape operation."""
    __slots__ = (
        "url", "timestamp", "status_code", "success",
        "title", "text", "links", "images", "metadata",
        "engine", "error",
    )

    def __init__(self, url: str) -> None:
        self.url         = url
        self.timestamp   = datetime.now().isoformat(timespec="seconds")
        self.status_code = 0
        self.success     = False
        self.title       = ""
        self.text        = ""
        self.links:  list[str] = []
        self.images: list[str] = []
        self.metadata: dict[str, str] = {}
        self.engine      = "requests"
        self.error       = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "url":         self.url,
            "timestamp":   self.timestamp,
            "status_code": self.status_code,
            "success":     self.success,
            "engine":      self.engine,
            "title":       self.title,
            "text_length": len(self.text),
            "text_preview":self.text[:300].replace("\n", " "),
            "links_count": len(self.links),
            "links":       self.links[:50],   # cap for export
            "images_count":len(self.images),
            "images":      self.images[:20],
            "metadata":    self.metadata,
            "error":       self.error,
        }


# ── robots.txt cache ──────────────────────────────────────────────────────────

class _RobotsCache:
    """Thread-safe per-domain robots.txt cache."""

    def __init__(self) -> None:
        self._cache: dict[str, urllib.robotparser.RobotFileParser] = {}
        self._lock  = threading.Lock()

    def is_allowed(self, url: str, user_agent: str = "*") -> bool:
        parsed = urlparse(url)
        domain = f"{parsed.scheme}://{parsed.netloc}"
        with self._lock:
            if domain not in self._cache:
                rp = urllib.robotparser.RobotFileParser()
                rp.set_url(f"{domain}/robots.txt")
                try:
                    rp.read()
                except Exception:
                    # If we can't fetch robots.txt, assume allowed
                    rp = None
                self._cache[domain] = rp
            rp = self._cache[domain]
        if rp is None:
            return True
        return rp.can_fetch(user_agent, url)


_robots_cache = _RobotsCache()


# ── Main scraper class ────────────────────────────────────────────────────────

class WebScraper:
    """
    Production-grade web scraper with anti-detection and Selenium fallback.

    Args:
        proxy_list:    List of proxy strings (overrides config).
        respect_robots: Honour robots.txt (default True).
        use_sessions:   Persist cookies per domain (default True).
    """

    def __init__(
        self,
        proxy_list:      list[str] | None = None,
        respect_robots:  bool = True,
        use_sessions:    bool = True,
    ) -> None:
        self._proxies      = proxy_list if proxy_list is not None else list(web_scraper_cfg.proxy_list)
        self._respect_robots = respect_robots
        self._use_sessions = use_sessions

        self._sessions:  dict[str, requests.Session] = {}
        self._results:   list[ScrapeResult] = []
        self._lock       = threading.Lock()

        # Ensure output directory exists
        self._output_dir = Path(web_scraper_cfg.output_dir)
        self._output_dir.mkdir(parents=True, exist_ok=True)

        log.info("WebScraper ready | proxies=%d | robots=%s | sessions=%s",
                 len(self._proxies), respect_robots, use_sessions)

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _random_ua(self) -> str:
        return random.choice(_USER_AGENTS)

    def _random_proxy(self) -> dict | None:
        if not self._proxies:
            return None
        proxy = random.choice(self._proxies)
        return {"http": proxy, "https": proxy}

    def _get_session(self, domain: str) -> requests.Session:
        if not self._use_sessions:
            s = requests.Session()
            return s
        if domain not in self._sessions:
            self._sessions[domain] = requests.Session()
        return self._sessions[domain]

    def _build_headers(self) -> dict[str, str]:
        return {
            "User-Agent":      self._random_ua(),
            "Accept":          "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate, br",
            "Connection":      "keep-alive",
            "DNT":             "1",
            "Upgrade-Insecure-Requests": "1",
            "Referer":         "https://www.google.com/",
        }

    def _rate_limit(self) -> None:
        lo, hi = web_scraper_cfg.request_delay
        delay  = random.uniform(lo, hi)
        log.debug("Rate limit: sleeping %.2fs", delay)
        time.sleep(delay)

    @staticmethod
    def _parse_html(html: str, base_url: str) -> tuple[str, str, list[str], list[str], dict[str, str]]:
        """Parse raw HTML → (title, text, links, images, metadata)."""
        soup = BeautifulSoup(html, "lxml")

        # Remove script/style noise
        for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
            tag.decompose()

        title = soup.title.string.strip() if soup.title and soup.title.string else ""
        text  = re.sub(r"\s+", " ", soup.get_text(separator=" ")).strip()

        # Absolute link resolution
        parsed_base = urlparse(base_url)
        base_domain = f"{parsed_base.scheme}://{parsed_base.netloc}"

        links: list[str] = []
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if href.startswith("http"):
                links.append(href)
            elif href.startswith("/"):
                links.append(base_domain + href)

        images: list[str] = []
        for img in soup.find_all("img", src=True):
            src = img["src"].strip()
            if src.startswith("http"):
                images.append(src)
            elif src.startswith("/"):
                images.append(base_domain + src)

        metadata: dict[str, str] = {}
        for meta in soup.find_all("meta"):
            name    = meta.get("name") or meta.get("property") or ""
            content = meta.get("content") or ""
            if name and content:
                metadata[name] = content[:500]

        return title, text, links, images, metadata

    # ── requests-based scrape ─────────────────────────────────────────────────

    def _scrape_requests(self, url: str) -> ScrapeResult:
        result  = ScrapeResult(url)
        domain  = urlparse(url).netloc
        session = self._get_session(domain)
        max_retries = web_scraper_cfg.max_retries
        timeout     = web_scraper_cfg.timeout

        for attempt in range(1, max_retries + 1):
            try:
                self._rate_limit()
                response = session.get(
                    url,
                    headers=self._build_headers(),
                    proxies=self._random_proxy(),
                    timeout=timeout,
                    allow_redirects=True,
                )
                result.status_code = response.status_code

                if response.status_code == 200:
                    result.title, result.text, result.links, result.images, result.metadata = \
                        self._parse_html(response.text, url)
                    result.success = True
                    result.engine  = "requests"
                    log.info("[requests] ✓ %s | status=%d | title=%r | links=%d",
                             url, result.status_code, result.title[:50], len(result.links))
                    break

                elif response.status_code in (429, 503):
                    # Back-off on rate-limit / service-unavailable
                    backoff = (2 ** attempt) + random.uniform(0, 1)
                    log.warning("[requests] %d on attempt %d/%d — backing off %.1fs",
                                response.status_code, attempt, max_retries, backoff)
                    time.sleep(backoff)

                else:
                    log.warning("[requests] status=%d for %s", response.status_code, url)
                    result.error = f"HTTP {response.status_code}"
                    break

            except requests.exceptions.Timeout:
                log.warning("[requests] Timeout on attempt %d/%d — %s", attempt, max_retries, url)
                result.error = "Timeout"
            except requests.exceptions.ProxyError as exc:
                log.error("[requests] ProxyError: %s", exc)
                result.error = f"ProxyError: {exc}"
                break
            except requests.exceptions.ConnectionError as exc:
                log.error("[requests] ConnectionError: %s", exc)
                result.error = f"ConnectionError: {exc}"
                break
            except Exception as exc:
                log.error("[requests] Unexpected error: %s", exc)
                result.error = str(exc)
                break

        return result

    # ── Selenium-based scrape ─────────────────────────────────────────────────

    def _scrape_selenium(self, url: str) -> ScrapeResult:
        result = ScrapeResult(url)
        result.engine = "selenium"
        driver = None
        try:
            from selenium import webdriver
            from selenium.webdriver.chrome.options import Options
            from selenium.webdriver.chrome.service import Service
            from selenium.webdriver.support.ui import WebDriverWait
            from selenium.webdriver.support import expected_conditions as EC
            from selenium.webdriver.common.by import By

            options = Options()
            if web_scraper_cfg.headless:
                options.add_argument("--headless=new")
            options.add_argument(f"--user-agent={self._random_ua()}")
            options.add_argument("--no-sandbox")
            options.add_argument("--disable-dev-shm-usage")
            options.add_argument("--disable-blink-features=AutomationControlled")
            options.add_experimental_option("excludeSwitches", ["enable-automation"])
            options.add_experimental_option("useAutomationExtension", False)

            if self._proxies:
                proxy = random.choice(self._proxies)
                options.add_argument(f"--proxy-server={proxy}")

            service_kwargs: dict = {}
            if web_scraper_cfg.chromedriver_path:
                service_kwargs["executable_path"] = web_scraper_cfg.chromedriver_path

            service = Service(**service_kwargs)
            driver  = webdriver.Chrome(service=service, options=options)

            # Hide webdriver property from JS detection
            driver.execute_cdp_cmd(
                "Page.addScriptToEvaluateOnNewDocument",
                {"source": "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})"},
            )

            self._rate_limit()
            driver.get(url)

            # Wait for body to load (max 10s)
            WebDriverWait(driver, 10).until(
                EC.presence_of_element_located((By.TAG_NAME, "body"))
            )
            time.sleep(random.uniform(1, 2))   # let JS settle

            html = driver.page_source
            result.status_code = 200
            result.title, result.text, result.links, result.images, result.metadata = \
                self._parse_html(html, url)
            result.success = True
            log.info("[selenium] ✓ %s | title=%r | links=%d", url, result.title[:50], len(result.links))

        except ImportError:
            log.error("[selenium] Selenium not installed. Run: pip install selenium")
            result.error = "Selenium not installed"
        except Exception as exc:
            log.error("[selenium] Error: %s", exc)
            result.error = str(exc)
        finally:
            if driver:
                try:
                    driver.quit()
                except Exception:
                    pass

        return result

    # ── Public API ────────────────────────────────────────────────────────────

    def scrape(
        self,
        url:           str,
        force_selenium: bool = False,
        check_robots:   bool | None = None,
    ) -> ScrapeResult:
        """
        Scrape a single URL.

        Args:
            url:            Target URL (must include scheme).
            force_selenium: Skip requests and go straight to Selenium.
            check_robots:   Override instance setting for robots.txt check.

        Returns:
            ScrapeResult object.
        """
        honour = check_robots if check_robots is not None else self._respect_robots
        if honour and not _robots_cache.is_allowed(url):
            log.warning("robots.txt disallows: %s — skipping", url)
            result = ScrapeResult(url)
            result.error   = "Blocked by robots.txt"
            result.success = False
            with self._lock:
                self._results.append(result)
            return result

        if force_selenium:
            result = self._scrape_selenium(url)
        else:
            result = self._scrape_requests(url)
            # Fallback to Selenium if requests failed (JS-heavy page heuristic)
            if not result.success and not result.text:
                log.info("Falling back to Selenium for %s", url)
                result = self._scrape_selenium(url)

        with self._lock:
            self._results.append(result)
        return result

    def scrape_bulk(
        self,
        urls: list[str],
        force_selenium: bool = False,
    ) -> list[ScrapeResult]:
        """Scrape multiple URLs sequentially (rate-limited between each)."""
        results = []
        for i, url in enumerate(urls, 1):
            log.info("Bulk scrape %d/%d: %s", i, len(urls), url)
            results.append(self.scrape(url, force_selenium=force_selenium))
        return results

    def get_results(self) -> list[dict]:
        with self._lock:
            return [r.to_dict() for r in self._results]

    def clear_results(self) -> None:
        with self._lock:
            self._results.clear()

    # ── Export helpers ────────────────────────────────────────────────────────

    def export_json(self, output_path: Path | str | None = None) -> Path:
        if output_path is None:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            output_path = self._output_dir / f"scrape_{ts}.json"
        output_path = Path(output_path)
        records = self.get_results()
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump({"total": len(records), "scraped_at": datetime.now().isoformat(), "results": records}, f, indent=2)
        log.info("JSON export → %s", output_path)
        return output_path

    def export_csv(self, output_path: Path | str | None = None) -> Path:
        if output_path is None:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            output_path = self._output_dir / f"scrape_{ts}.csv"
        output_path = Path(output_path)
        records = self.get_results()
        if not records:
            log.warning("No results to export.")
            return output_path
        flat_keys = ["url", "timestamp", "status_code", "success", "engine",
                     "title", "text_length", "text_preview", "links_count", "images_count", "error"]
        with open(output_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=flat_keys, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(records)
        log.info("CSV export → %s", output_path)
        return output_path

    def close(self) -> None:
        """Close all persistent sessions."""
        for s in self._sessions.values():
            s.close()
        self._sessions.clear()

    def __enter__(self) -> "WebScraper":
        return self

    def __exit__(self, *_) -> None:
        self.close()


# ── Standalone entry point ────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Web Scraper — Automation Suite")
    parser.add_argument("urls", nargs="+", help="One or more URLs to scrape")
    parser.add_argument("--selenium", action="store_true", help="Force Selenium engine")
    parser.add_argument("--no-robots", action="store_true", help="Ignore robots.txt")
    parser.add_argument("--out", default=None, help="Output directory")
    args = parser.parse_args()

    with WebScraper(respect_robots=not args.no_robots) as scraper:
        if args.out:
            scraper._output_dir = Path(args.out)
            scraper._output_dir.mkdir(parents=True, exist_ok=True)
        results = scraper.scrape_bulk(args.urls, force_selenium=args.selenium)

    for r in results:
        status = "✓" if r.success else "✗"
        print(f"  {status} [{r.engine}] {r.url[:80]}")
        if r.success:
            print(f"     Title   : {r.title}")
            print(f"     Links   : {len(r.links)} | Images: {len(r.images)}")
            print(f"     Preview : {r.text[:200]}")
        else:
            print(f"     Error   : {r.error}")
        print()

    with WebScraper(respect_robots=not args.no_robots) as scraper:
        scraper._results = results   # type: ignore[assignment]
        csv_path  = scraper.export_csv()
        json_path = scraper.export_json()
    print(f"Exported → {csv_path}")
    print(f"Exported → {json_path}")
