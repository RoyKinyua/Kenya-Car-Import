"""Postgres connection + table writes."""
from __future__ import annotations

import math
import re

import pandas as pd
from loguru import logger
from sqlalchemy import MetaData, Table, create_engine, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Engine

import config

_engine = None
_listings_table = None


def get_engine():
    global _engine
    if _engine is None:
        _engine = create_engine(config.DB_URL, future=True)
    return _engine


def init_db():
    sql = (config.ROOT / "schema.sql").read_text()
    clean = re.sub(r"--[^\n]*", "", sql)
    with get_engine().begin() as conn:
        for stmt in clean.split(";"):
            if stmt.strip():
                conn.exec_driver_sql(stmt)
    logger.success("db initialized")


def _table():
    global _listings_table
    if _listings_table is None:
        _listings_table = Table("listings", MetaData(), autoload_with=get_engine())
    return _listings_table


def _scrub(v):
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    return v


def write_listings(df):
    if df.empty:
        return 0

    df = df.copy()

    for col in ("year", "mileage_km", "engine_cc", "age_years"):
        if col in df.columns:
            df[col] = df[col].apply(
                lambda v: int(v) if v is not None and pd.notna(v) else None
            )

    float_cols = [
        "price_fob_usd", "customs_kes", "import_duty_kes", "excise_kes",
        "vat_kes", "idf_kes", "rdl_kes", "shipping_kes",
        "clearance_kes", "landed_kes",
    ]
    for col in float_cols:
        if col in df.columns:
            df[col] = df[col].apply(
                lambda v: float(v) if v is not None and pd.notna(v) else None
            )

    if "kra_eligible" in df.columns:
        df["kra_eligible"] = df["kra_eligible"].apply(
            lambda v: bool(v) if v is not None and pd.notna(v) else None
        )

    rows = df.where(pd.notna(df), None).to_dict("records")
    rows = [{k: _scrub(v) for k, v in r.items()} for r in rows]

    tbl = _table()
    inserted = 0
    failed = 0
    eng = get_engine()

    for i, row in enumerate(rows):
        stmt = pg_insert(tbl).values([row]).on_conflict_do_nothing(
            constraint="listings_source_unique",
        )
        try:
            with eng.begin() as conn:
                result = conn.execute(stmt)
                if result.rowcount and result.rowcount > 0:
                    inserted += 1
        except Exception as e:
            failed += 1
            if failed <= 3:
                logger.error(f"row {i} failed: {type(e).__name__}: {e}")
                logger.error(f"  source_id={row.get('source_id')}")

    logger.info(f"wrote {inserted}, failed {failed}, total {len(rows)}")
    return inserted


def read_current_listings():
    with get_engine().connect() as conn:
        return pd.read_sql(text("SELECT * FROM current_listings"), conn)
