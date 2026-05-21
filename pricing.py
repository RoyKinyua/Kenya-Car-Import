"""
Kenya landed-cost calculator.

KRA values used cars off CRSP (Current Retail Selling Price), not invoice:
    customs_value = CRSP × (1 - depreciation_for_age)
Then the duty stack:
    import_duty = 25% × customs
    excise      = rate(fuel, cc) × (customs + import_duty)
    vat         = 16% × (customs + import_duty + excise)
    idf         = 3.5% × customs   (min 5,000 KES)
    rdl         = 2%   × customs
    landed      = customs + import_duty + excise + vat + idf + rdl
                  + shipping + clearance

NOTE: Rates change every Finance Act. Verify before quoting.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timezone

import pandas as pd
from loguru import logger

import config

# --- statutory rates (verify against current Finance Act) ---
IMPORT_DUTY_RATE = 0.25
VAT_RATE = 0.16
IDF_RATE = 0.035
IDF_MIN_KES = 5_000.0
RDL_RATE = 0.02

EXCISE_RATES = {
    "low": 0.20,    # ≤1500cc petrol/diesel/hybrid
    "mid": 0.25,    # 1500-2500cc petrol or 1500-3000cc diesel
    "high": 0.35,   # >2500cc petrol or >3000cc diesel
    "ev": 0.10,     # battery EVs
}

# Depreciation by months since first registration (KRA schedule).
DEPRECIATION_TABLE = [
    (6, 0.05), (12, 0.15), (24, 0.20), (36, 0.30), (48, 0.40),
    (60, 0.50), (72, 0.55), (84, 0.60), (96, 0.65),  # ≤8 years
]


@dataclass(frozen=True)
class PricingResult:
    customs_kes: float
    import_duty_kes: float
    excise_kes: float
    vat_kes: float
    idf_kes: float
    rdl_kes: float
    shipping_kes: float
    clearance_kes: float
    landed_kes: float

    def as_dict(self) -> dict:
        return asdict(self)


def excise_bracket(fuel_type: str | None, engine_cc: int | None) -> str:
    """KRA excise bracket from fuel + engine cc."""
    fuel = (fuel_type or "").lower()
    cc = engine_cc or 0
    if fuel == "ev":
        return "ev"
    if fuel == "hybrid":
        return "low" if cc <= 1500 else "mid"
    if fuel == "diesel":
        return "low" if cc <= 1500 else "mid" if cc <= 3000 else "high"
    return "low" if cc <= 1500 else "mid" if cc <= 2500 else "high"


def body_class(body_type: str | None) -> str:
    """Coarser class for shipping cost lookup."""
    bt = (body_type or "").lower()
    if bt in ("sedan", "hatchback", "coupe", "convertible", "kei"):
        return "sedan"
    if bt in ("suv", "wagon"):
        return "suv"
    if bt in ("van", "minivan"):
        return "van"
    if bt in ("truck", "pickup"):
        return "truck"
    return "default"


def depreciation_factor(year: int, *, reference: datetime | None = None) -> float:
    """Depreciation fraction off CRSP for a car of given model year."""
    ref = reference or datetime.now(timezone.utc)
    months = max(0, (ref.year - year) * 12 + ref.month - 1)
    for cap, dep in DEPRECIATION_TABLE:
        if months <= cap:
            return dep
    return DEPRECIATION_TABLE[-1][1]


def lookup_crsp(make: str, model: str, year: int) -> float | None:
    """Find a CRSP value from kra_crsp.csv if it exists. Returns None otherwise."""
    if not config.KRA_CRSP_PATH.exists():
        return None
    df = pd.read_csv(config.KRA_CRSP_PATH)
    hits = df[
        (df["make"].str.lower() == make.lower())
        & (df["model"].str.lower().str.startswith(model.lower().split()[0]))
    ]
    if hits.empty:
        return None
    if (hits["model_year"] == year).any():
        return float(hits.loc[hits["model_year"] == year, "crsp_kes"].iloc[0])
    hits = hits.assign(diff=(hits["model_year"] - year).abs()).sort_values("diff")
    return float(hits["crsp_kes"].iloc[0])


def compute_landed(
    make: str,
    model: str,
    year: int,
    engine_cc: int | None,
    fuel_type: str | None,
    body_type: str | None,
    price_fob_usd: float,
) -> PricingResult:
    """Full landed-cost calculation for one car."""
    # 1. Customs value
    crsp = lookup_crsp(make, model, year)
    if crsp is None:
        crsp = price_fob_usd * config.USD_TO_KES * 1.15

    customs = crsp * (1 - depreciation_factor(year))

    # 2. Duty stack
    import_duty = IMPORT_DUTY_RATE * customs
    bracket = excise_bracket(fuel_type, engine_cc)
    excise = EXCISE_RATES[bracket] * (customs + import_duty)
    vat = VAT_RATE * (customs + import_duty + excise)
    idf = max(IDF_RATE * customs, IDF_MIN_KES)
    rdl = RDL_RATE * customs

    # 3. Logistics
    shipping_usd = config.SHIPPING_USD.get(
        body_class(body_type), config.SHIPPING_USD["default"]
    )
    shipping = shipping_usd * config.USD_TO_KES
    clearance = config.CLEARANCE_KES

    landed = customs + import_duty + excise + vat + idf + rdl + shipping + clearance

    return PricingResult(
        customs_kes=round(customs, 2),
        import_duty_kes=round(import_duty, 2),
        excise_kes=round(excise, 2),
        vat_kes=round(vat, 2),
        idf_kes=round(idf, 2),
        rdl_kes=round(rdl, 2),
        shipping_kes=round(shipping, 2),
        clearance_kes=round(clearance, 2),
        landed_kes=round(landed, 2),
    )


def price_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Add all pricing columns to a DataFrame of enriched listings."""
    if df.empty:
        return df
    results = []
    for _, row in df.iterrows():
        r = compute_landed(
            make=row["make"], model=row["model"], year=int(row["year"]),
            engine_cc=row.get("engine_cc"), fuel_type=row.get("fuel_type"),
            body_type=row.get("body_type"),
            price_fob_usd=float(row["price_fob_usd"]),
        )
        results.append(r.as_dict())
    return pd.concat([df, pd.DataFrame(results, index=df.index)], axis=1)
