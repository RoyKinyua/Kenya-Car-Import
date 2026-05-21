"""
BaseScraper — shared plumbing for every source-specific scraper.

Subclasses fill in just two methods:
    iter_listing_urls(pages) -> yields detail page URLs
    parse_listing(html, url) -> returns a dict (or None to skip)

The base class handles HTTP retries, polite delays, and JSONL output.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import requests
from loguru import logger
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

# Allow `python -m scrapers.beforward` from project root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config


class BaseScraper(ABC):
    source_name: str = "base"  # MUST override

    def __init__(self):
        if self.source_name == "base":
            raise ValueError(f"{type(self).__name__} must set source_name")

        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": config.SCRAPER_USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
        })
        self.out_dir = config.RAW_DIR / self.source_name
        self.out_dir.mkdir(parents=True, exist_ok=True)

    # --- subclass contract ---

    @abstractmethod
    def iter_listing_urls(self, pages: int) -> Iterator[str]:
        """Yield detail-page URLs. Implement pagination here."""

    @abstractmethod
    def parse_listing(self, html: str, url: str) -> dict[str, Any] | None:
        """Parse one detail page. Return canonical dict or None to skip."""

    # --- shared HTTP ---

    @retry(
        stop=stop_after_attempt(config.SCRAPER_MAX_RETRIES),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        retry=retry_if_exception_type((requests.RequestException,)),
        reraise=True,
    )
    def _get(self, url: str) -> str:
        resp = self.session.get(url, timeout=config.SCRAPER_TIMEOUT)
        resp.raise_for_status()
        return resp.text

    def _sleep(self):
        time.sleep(random.uniform(*config.SCRAPER_DELAY_RANGE))

    # --- orchestrator ---

    def scrape(self, pages: int = 1, limit: int | None = None) -> Path:
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_path = self.out_dir / f"{ts}.jsonl"
        n_seen = n_kept = 0

        with out_path.open("w", encoding="utf-8") as f:
            for url in self.iter_listing_urls(pages):
                if limit and n_seen >= limit:
                    break
                n_seen += 1
                try:
                    html = self._get(url)
                    rec = self.parse_listing(html, url)
                except Exception as e:
                    logger.warning(f"[{self.source_name}] {url}: {e}")
                    rec = None
                finally:
                    self._sleep()

                if rec is None:
                    continue
                rec.setdefault("source", self.source_name)
                rec.setdefault("scraped_at", datetime.now(timezone.utc).isoformat())
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                n_kept += 1
                if n_kept % 25 == 0:
                    logger.info(f"[{self.source_name}] {n_kept}/{n_seen}")

        logger.success(f"[{self.source_name}] {n_kept}/{n_seen} → {out_path}")
        return out_path

    @classmethod
    def main(cls):
        parser = argparse.ArgumentParser(description=f"Scrape {cls.source_name}")
        parser.add_argument("--pages", type=int, default=1)
        parser.add_argument("--limit", type=int, default=None)
        args = parser.parse_args()
        cls().scrape(pages=args.pages, limit=args.limit)
