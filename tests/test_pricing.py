"""Smoke tests for the pricing engine and pipeline normalization."""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pricing
import pipeline


# --- excise brackets ---------------------------------------------------

def test_excise_low_petrol():
    assert pricing.excise_bracket("petrol", 1300) == "low"


def test_excise_mid_petrol():
    assert pricing.excise_bracket("petrol", 2000) == "mid"


def test_excise_high_petrol():
    assert pricing.excise_bracket("petrol", 3500) == "high"


def test_excise_ev():
    assert pricing.excise_bracket("ev", 0) == "ev"


def test_excise_diesel_brackets():
    assert pricing.excise_bracket("diesel", 1500) == "low"
    assert pricing.excise_bracket("diesel", 2500) == "mid"
    assert pricing.excise_bracket("diesel", 3500) == "high"


# --- depreciation ------------------------------------------------------

def test_depreciation_brackets():
    ref = datetime(2026, 1, 1)
    assert pricing.depreciation_factor(2023, reference=ref) == 0.30
    assert pricing.depreciation_factor(2018, reference=ref) == 0.65
    assert pricing.depreciation_factor(2026, reference=ref) == 0.05


# --- compute_landed end-to-end ----------------------------------------

def test_compute_landed_runs():
    r = pricing.compute_landed(
        make="Toyota", model="Corolla Axio", year=2018,
        engine_cc=1500, fuel_type="petrol", body_type="sedan",
        price_fob_usd=5500,
    ).as_dict()
    assert r["customs_kes"] > 0
    assert r["import_duty_kes"] > 0
    assert r["landed_kes"] > r["customs_kes"]
    assert r["idf_kes"] >= pricing.IDF_MIN_KES


# --- normalize --------------------------------------------------------

def test_normalize_make_aliases():
    rec = {
        "source": "test", "source_id": "1", "url": "x",
        "make": "TOYOTA", "model": "Corolla Axio",
        "year": "2018", "price_fob_usd": "5,500",
        "scraped_at": "2026-05-20T00:00:00Z",
    }
    n = pipeline.normalize_record(rec)
    assert n is not None
    assert n["make"] == "Toyota"
    assert n["year"] == 2018
    assert n["price_fob_usd"] == 5500.0


def test_normalize_fuel_alias():
    rec = {
        "source": "test", "source_id": "1", "url": "x",
        "make": "Honda", "model": "Fit", "year": 2019,
        "fuel_type": "GASOLINE", "price_fob_usd": 4000,
        "scraped_at": "2026-05-20T00:00:00Z",
    }
    n = pipeline.normalize_record(rec)
    assert n["fuel_type"] == "petrol"


def test_normalize_drops_missing():
    assert pipeline.normalize_record({"make": "Toyota"}) is None
