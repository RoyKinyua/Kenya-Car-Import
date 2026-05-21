"""BeForward scraper."""
from __future__ import annotations

import re
from typing import Any, Iterator
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from loguru import logger

from scrapers.base import BaseScraper

_NUM_RE = re.compile(r"-?\d[\d,]*\.?\d*")


def _to_int(s):
    if not s:
        return None
    m = _NUM_RE.search(str(s))
    return int(float(m.group(0).replace(",", ""))) if m else None


def _to_float(s):
    if not s:
        return None
    m = _NUM_RE.search(str(s))
    return float(m.group(0).replace(",", "")) if m else None


def _read_pickup_specs(soup):
    out = {}
    block = soup.select_one("div.pickup-specification table")
    if not block:
        return out
    rows = block.find_all("tr")
    if len(rows) < 2:
        return out
    labels = [td.get_text(strip=True).lower() for td in rows[0].find_all("td")]
    values = [td.get_text(strip=True) for td in rows[1].find_all("td")]
    for label, val in zip(labels, values):
        out[label] = val
    return out


class BeForwardScraper(BaseScraper):
    source_name = "beforward"
    BASE = "https://www.beforward.jp"
    INDEX_FILTERS = "sar=steering/steering=Right/tp_country_id=27"

    def _index_url(self, page):
        if page <= 1:
            return f"{self.BASE}/stocklist/{self.INDEX_FILTERS}/"
        return f"{self.BASE}/stocklist/page={page}/{self.INDEX_FILTERS}/"

    def iter_listing_urls(self, pages):
        for page in range(1, pages + 1):
            url = self._index_url(page)
            logger.info(f"index page {page}: {url}")
            try:
                html = self._get(url)
            except Exception as e:
                logger.error(f"index {page}: {e}")
                continue
            soup = BeautifulSoup(html, "lxml")
            for a in soup.select("a.vehicle-url-link[href]"):
                href = a["href"]
                if "/id/" not in href:
                    continue
                yield urljoin(self.BASE, href)
            self._sleep()

    def parse_listing(self, html, url):
        soup = BeautifulSoup(html, "lxml")

        m = re.search(r"/id/(\d+)", url)
        source_id = m.group(1) if m else None
        if not source_id:
            return None

        specs = _read_pickup_specs(soup)

        url_parts = [p for p in url.split("/") if p]
        make = model = None
        try:
            idx = url_parts.index("id")
            make = url_parts[idx - 3].replace("-", " ").title()
            model = url_parts[idx - 2].replace("-", " ").title()
        except (ValueError, IndexError):
            pass

        price_el = soup.select_one("span.price.ip-usd-price")
        price = _to_float(price_el.get_text() if price_el else None)

        if not (make and model and price):
            logger.debug(f"missing required fields for {url}")
            return None

        year = None
        if specs.get("year"):
            m_year = re.search(r"\d{4}", specs["year"])
            if m_year:
                year = int(m_year.group(0))

        fuel = specs.get("fuel", "").lower()
        if "hybrid" in fuel:
            fuel = "hybrid"
        elif "diesel" in fuel:
            fuel = "diesel"
        elif "petrol" in fuel or "gasoline" in fuel:
            fuel = "petrol"
        elif "ev" in fuel or "electric" in fuel:
            fuel = "ev"
        else:
            fuel = fuel or None

        return {
            "source_id": source_id,
            "url": url,
            "make": make,
            "model": model,
            "year": year,
            "mileage_km": _to_int(specs.get("mileage")),
            "engine_cc": _to_int(specs.get("engine")),
            "fuel_type": fuel,
            "transmission": (specs.get("trans.") or specs.get("transmission") or "").lower() or None,
            "drive": "rhd",
            "body_type": None,
            "color": None,
            "price_fob_usd": price,
            "location": None,
        }


if __name__ == "__main__":
    BeForwardScraper.main()
