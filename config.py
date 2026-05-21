from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

#paths
ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
ARTIFACTS_DIR = ROOT / "artifacts"
for d in (RAW_DIR, ARTIFACTS_DIR):
    d.mkdir(parents=True, exist_ok=True)

#database
DB_URL = os.getenv(
    "DB_URL", "postgresql+psycopg://postgres:postgres@localhost:5432/cars",
)

#fx + shipping 
USD_TO_KES = float(os.getenv("USD_TO_KES", "129.50"))
JPY_TO_USD = float(os.getenv("JPY_TO_USD", "0.0065"))   # ~1 USD = 155 JPY

# Japan → Mombasa RoRo shipping, USD
SHIPPING_USD = {
    "sedan": 1200, "suv": 1500, "truck": 2000, "van": 1400, "default": 1300,
}
CLEARANCE_KES = 95_000.0   # Mombasa clearance + Nairobi registration + agent

# kra
KRA_MAX_AGE_YEARS = 8      # statutory import age limit
KRA_CRSP_PATH = ROOT / "kra_crsp.csv"  # optional; falls back to FOB × 1.15

# scrapers
SCRAPER_DELAY_RANGE = (2.0, 5.0)
SCRAPER_USER_AGENT = (
    "Mozilla/5.0 (compatible; kenya-car-import/0.1; +contact@example.com)"
)
SCRAPER_TIMEOUT = 30
SCRAPER_MAX_RETRIES = 3

#canonical schema
CANONICAL_FIELDS = (
    "source", "source_id", "url", "make", "model", "year",
    "mileage_km", "engine_cc", "fuel_type", "transmission", "drive",
    "body_type", "color", "price_fob_usd", "location", "scraped_at",
)
