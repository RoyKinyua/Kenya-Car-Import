from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from loguru import logger
from rapidfuzz import fuzz

import config
import db
import pricing


# ============================================================================
# normalize
# ============================================================================

MAKE_ALIASES = {
    "toyota": "Toyota", "nissan": "Nissan", "honda": "Honda", "mazda": "Mazda",
    "subaru": "Subaru", "mitsubishi": "Mitsubishi", "suzuki": "Suzuki",
    "daihatsu": "Daihatsu", "isuzu": "Isuzu", "lexus": "Lexus",
    "mercedes": "Mercedes-Benz", "mercedes-benz": "Mercedes-Benz",
    "bmw": "BMW", "audi": "Audi", "vw": "Volkswagen",
    "volkswagen": "Volkswagen",
}

FUEL_ALIASES = {
    "petrol": "petrol", "gasoline": "petrol", "gas": "petrol",
    "diesel": "diesel", "hybrid": "hybrid", "hev": "hybrid", "phev": "hybrid",
    "ev": "ev", "electric": "ev", "lpg": "lpg", "cng": "cng",
}

TRANSMISSION_ALIASES = {
    "automatic": "auto", "auto": "auto", "at": "auto",
    "cvt": "cvt", "manual": "manual", "mt": "manual",
    "amt": "amt", "dct": "dct",
}

BODY_ALIASES = {
    "sedan": "sedan", "saloon": "sedan", "hatchback": "hatchback",
    "wagon": "wagon", "estate": "wagon", "suv": "suv", "crossover": "suv",
    "minivan": "van", "van": "van", "pickup": "truck", "truck": "truck",
    "coupe": "coupe", "convertible": "convertible", "kei": "kei",
}

_NUM_RE = re.compile(r"-?\d[\d,]*\.?\d*")


def _to_int(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    m = _NUM_RE.search(str(v))
    return int(float(m.group(0).replace(",", ""))) if m else None


def _to_float(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = _NUM_RE.search(str(v))
    return float(m.group(0).replace(",", "")) if m else None


def _norm_str(s):
    if s is None:
        return None
    s = str(s).strip()
    return s or None


def _norm_enum(s, table):
    s = _norm_str(s)
    return table.get(s.lower(), s.lower()) if s else None


def normalize_record(rec: dict) -> dict | None:
    """Clean one raw record. Returns None if it should be dropped."""
    rec = dict(rec)

    # make: alias lookup, then title-case
    make = _norm_str(rec.get("make"))
    if make:
        make = MAKE_ALIASES.get(make.lower(), make.title())

    out = {
        "source":        _norm_str(rec.get("source")),
        "source_id":     _norm_str(rec.get("source_id")),
        "url":           _norm_str(rec.get("url")),
        "make":          make,
        "model":         _norm_str(rec.get("model")),
        "year":          _to_int(rec.get("year")),
        "mileage_km":    _to_int(rec.get("mileage_km")),
        "engine_cc":     _to_int(rec.get("engine_cc")),
        "fuel_type":     _norm_enum(rec.get("fuel_type"), FUEL_ALIASES),
        "transmission":  _norm_enum(rec.get("transmission"), TRANSMISSION_ALIASES),
        "drive":         (rec.get("drive") or "rhd").lower(),
        "body_type":     _norm_enum(rec.get("body_type"), BODY_ALIASES),
        "color":         _norm_str(rec.get("color")),
        "price_fob_usd": _to_float(rec.get("price_fob_usd")),
        "location":      _norm_str(rec.get("location")),
        "scraped_at":    rec.get("scraped_at"),
    }

    # required fields
    required = ("source", "source_id", "url", "make", "model", "year",
                "price_fob_usd", "scraped_at")
    if not all(out.get(k) for k in required):
        return None

    # sanity bounds
    if not (1980 <= out["year"] <= 2030):
        return None
    if not (100 <= out["price_fob_usd"] <= 500_000):
        return None
    if out.get("mileage_km") is not None and not (0 <= out["mileage_km"] <= 2_000_000):
        out["mileage_km"] = None
    if out.get("engine_cc") is not None and not (50 <= out["engine_cc"] <= 10_000):
        out["engine_cc"] = None

    return out


def load_raw(sources: list[str] | None = None) -> pd.DataFrame:
    """Read every JSONL in data/raw/ (optionally filtered by source folder)."""
    folders = [config.RAW_DIR / s for s in sources] if sources else \
              [p for p in config.RAW_DIR.iterdir() if p.is_dir()]

    rows = []
    n_raw = 0
    for folder in folders:
        if not folder.exists():
            logger.warning(f"no folder: {folder}")
            continue
        for path in sorted(folder.glob("*.jsonl")):
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                n_raw += 1
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                cleaned = normalize_record(rec)
                if cleaned:
                    rows.append(cleaned)

    logger.info(f"normalize: kept {len(rows)} / {n_raw} raw rows")
    return pd.DataFrame(rows)


# ============================================================================
# enrich
# ============================================================================

def enrich(df: pd.DataFrame) -> pd.DataFrame:
    """Add derived columns: age, KRA eligibility, excise bracket, body class."""
    if df.empty:
        return df
    df = df.copy()
    year_now = datetime.now(timezone.utc).year

    df["age_years"] = (year_now - df["year"]).clip(lower=0).astype(int)
    df["kra_eligible"] = df["age_years"] <= config.KRA_MAX_AGE_YEARS
    df["excise_bracket"] = df.apply(
        lambda r: pricing.excise_bracket(r.get("fuel_type"), r.get("engine_cc")),
        axis=1,
    )
    df["body_class"] = df["body_type"].apply(pricing.body_class)
    return df


# ============================================================================
# deduplicate
# ============================================================================

def deduplicate(df: pd.DataFrame, *,
                mileage_tolerance: int = 500,
                price_tolerance: float = 0.10,
                model_threshold: int = 88) -> pd.DataFrame:
    """Assign cluster_id to each row. Same physical car across sources gets
    the same id."""
    if df.empty:
        df["cluster_id"] = []
        return df

    df = df.copy().reset_index(drop=True)

    # blocking key: exact match on coarse attributes
    df["_block"] = (
        df["make"].str.lower() + "|" +
        df["year"].astype(str) + "|" +
        df["engine_cc"].fillna(-1).astype(int).astype(str) + "|" +
        df.get("transmission", pd.Series([None] * len(df))).fillna("?").astype(str)
    )

    cluster_ids: dict[int, str] = {}

    for _, sub in df.groupby("_block"):
        if len(sub) == 1:
            i = sub.index[0]
            cluster_ids[i] = _cluster_id(df.loc[i])
            continue

        used = set()
        for i in sub.index:
            if i in used:
                continue
            cid = _cluster_id(df.loc[i])
            cluster_ids[i] = cid
            used.add(i)
            mi = sub.loc[i, "mileage_km"] or 0
            pi = sub.loc[i, "price_fob_usd"]
            modeli = sub.loc[i, "model"]
            for j in sub.index:
                if j in used:
                    continue
                mj = sub.loc[j, "mileage_km"] or 0
                pj = sub.loc[j, "price_fob_usd"]
                if abs(mi - mj) > mileage_tolerance:
                    continue
                if pi and pj and abs(pi - pj) / pi > price_tolerance:
                    continue
                if fuzz.token_set_ratio(modeli, sub.loc[j, "model"]) < model_threshold:
                    continue
                cluster_ids[j] = cid
                used.add(j)

    df["cluster_id"] = df.index.map(cluster_ids.get)
    df = df.drop(columns=["_block"])

    n_clusters = df["cluster_id"].nunique()
    logger.info(f"dedupe: {len(df)} → {n_clusters} clusters")
    return df


def _cluster_id(row: pd.Series) -> str:
    payload = f"{row['make']}|{row['model']}|{row['year']}|" \
              f"{row.get('engine_cc')}|{row.get('mileage_km')}"
    return f"c_{hashlib.md5(payload.encode()).hexdigest()[:12]}"


# ============================================================================
# orchestrator
# ============================================================================

def run(sources: list[str] | None = None) -> int:
    df = load_raw(sources)
    if df.empty:
        logger.warning("nothing to process")
        return 0

    df = enrich(df)
    df = pricing.price_dataframe(df)
    df = deduplicate(df)
    return db.write_listings(df)


def main():
    parser = argparse.ArgumentParser(description="Run the data pipeline")
    parser.add_argument("--source", action="append", default=None,
                        help="only process this source (repeatable)")
    args = parser.parse_args()

    db.init_db()
    n = run(sources=args.source)
    logger.success(f"pipeline complete; {n} new listings persisted")


if __name__ == "__main__":
    main()
