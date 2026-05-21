from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from bs4 import BeautifulSoup
from loguru import logger

import config
from scrapers.base import BaseScraper


def _parse_european_int(s):
    """\"54.000\" -> 54000, \"1.440.000\" -> 1440000."""
    if not s:
        return None
    digits = re.sub(r"[^\d]", "", str(s))
    return int(digits) if digits else None


def _to_int(s):
    return _parse_european_int(s)


class AAAJapanScraper(BaseScraper):
    source_name = "aaajapan"
    BASE = "https://aaajapan.com"
    INDEX = f"{BASE}/cars-available"

    def iter_listing_urls(self, pages):
        return iter([])

    def parse_listing(self, html, url):
        return None

    def scrape(self, pages=1, limit=None):
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_path = self.out_dir / f"{ts}.jsonl"
        n_seen = n_kept = 0

        with out_path.open("w", encoding="utf-8") as f:
            for page in range(1, pages + 1):
                url = f"{self.INDEX}?page={page}"
                logger.info(f"index page {page}: {url}")
                try:
                    html = self._get(url)
                except Exception as e:
                    logger.error(f"index {page}: {e}")
                    continue

                soup = BeautifulSoup(html, "lxml")

                cars = soup.select("[itemtype*=\"schema.org/Car\"]")
                if not cars:
                    cars = []
                    for a in soup.select("a[href*=\"/cars-available/\"]"):
                        parent = a.find_parent("div", class_="row") or a.find_parent("div")
                        if parent and parent not in cars:
                            cars.append(parent)

                logger.info(f"  found {len(cars)} car blocks on page {page}")

                for card in cars:
                    if limit and n_seen >= limit:
                        break
                    n_seen += 1
                    rec = self._parse_card(card)
                    if rec is None:
                        continue
                    rec["source"] = self.source_name
                    rec["scraped_at"] = datetime.now(timezone.utc).isoformat()
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    n_kept += 1

                if limit and n_seen >= limit:
                    break
                self._sleep()

        logger.success(f"[{self.source_name}] {n_kept}/{n_seen} -> {out_path}")
        return out_path

    def _parse_card(self, card):
        link = card.select_one("a[href*=\"/cars-available/\"]")
        if not link:
            return None
        href = link.get("href", "")
        slug = href.rstrip("/").rsplit("/", 1)[-1]
        if not slug:
            return None
        full_url = href if href.startswith("http") else self.BASE + href

        # Pull all label/value pairs from the spec list
        specs = {}
        for label_div in card.select("div.descrStrStock"):
            label = label_div.get_text(strip=True).rstrip(":").lower()
            value_div = label_div.find_next_sibling("div")
            if value_div:
                specs[label] = value_div.get_text(strip=True)

        make = specs.get("brand")
        model = specs.get("model")
        if not (make and model):
            return None

        # Fuel
        fuel = (specs.get("fuel") or "").lower()
        if "hybrid" in fuel:
            fuel = "hybrid"
        elif "diesel" in fuel:
            fuel = "diesel"
        elif "gasoline" in fuel or "petrol" in fuel:
            fuel = "petrol"
        elif "ev" in fuel or "electric" in fuel:
            fuel = "ev"
        else:
            fuel = fuel or None

        # Transmission: "AT" / "MT" / "CVT"
        gearbox = (specs.get("gearbox") or specs.get("transmission") or "").upper()
        if gearbox == "AT":
            transmission = "auto"
        elif gearbox == "MT":
            transmission = "manual"
        elif gearbox == "CVT":
            transmission = "cvt"
        else:
            transmission = gearbox.lower() or None

        # Price: "1.440.000 JPY" -> JPY int -> USD via config.JPY_TO_USD
        price_jpy = _parse_european_int(specs.get("price"))
        price_usd = round(price_jpy * config.JPY_TO_USD, 2) if price_jpy else None

        # Engine: "2000cc" -> 2000
        engine_cc = None
        if specs.get("engine"):
            m = re.search(r"\d+", specs["engine"])
            if m:
                engine_cc = int(m.group(0))

        return {
            "source_id": slug,
            "url": full_url,
            "make": make,
            "model": model,
            "year": _to_int(specs.get("year")),
            "mileage_km": _to_int(specs.get("mileage (km)") or specs.get("mileage")),
            "engine_cc": engine_cc,
            "fuel_type": fuel,
            "transmission": transmission,
            "drive": "rhd",
            "body_type": specs.get("body type") or specs.get("body"),
            "color": specs.get("colour") or specs.get("color"),
            "price_fob_usd": price_usd,
            "location": specs.get("location"),
        }


if __name__ == "__main__":
    AAAJapanScraper.main()
