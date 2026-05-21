from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from loguru import logger
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBRegressor

import config
import db

NUMERIC = ["year", "mileage_km", "engine_cc", "age_years"]
CATEGORICAL = ["make", "model", "fuel_type", "transmission",
               "body_type", "excise_bracket"]
ALL_FEATURES = NUMERIC + CATEGORICAL
TARGET = "landed_kes"

MODELS = {
    "linear":   LinearRegression(),
    "rf":       RandomForestRegressor(
                    n_estimators=300, max_depth=None,
                    min_samples_leaf=2, n_jobs=-1, random_state=42,
                ),
    "xgboost":  XGBRegressor(
                    n_estimators=600, max_depth=6, learning_rate=0.05,
                    subsample=0.8, colsample_bytree=0.8,
                    random_state=42, tree_method="hist",
                ),
}


def _preprocessor() -> ColumnTransformer:
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import Pipeline as SkPipeline
    return ColumnTransformer([
        ("num", SkPipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("scale", StandardScaler()),
        ]), NUMERIC),
        ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False),
         CATEGORICAL),
    ])


def load_training_data() -> pd.DataFrame:
    eng = db.get_engine()
    with eng.connect() as conn:
        df = pd.read_sql(
            f"SELECT {', '.join(ALL_FEATURES + [TARGET])} FROM listings "
            f"WHERE {TARGET} IS NOT NULL",
            conn,
        )
    # categoricals must be strings for OneHotEncoder; fill nulls so the
    # encoder doesn't trip over NaN.
    for col in CATEGORICAL:
        df[col] = df[col].fillna("unknown").astype(str)
    return df.dropna(subset=[TARGET])


def train(min_rows: int = 200) -> dict:
    """Train all three models on the same split. Save each separately."""
    df = load_training_data()
    if len(df) < min_rows:
        raise RuntimeError(
            f"need at least {min_rows} rows; have {len(df)}. "
            f"Run scrapers + pipeline.py first.",
        )

    X = df[ALL_FEATURES]
    y = df[TARGET]
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42,
    )

    metrics: dict[str, dict] = {}
    for name, model in MODELS.items():
        logger.info(f"training {name}...")
        pipe = Pipeline([
            ("pre", _preprocessor()),
            ("model", model),
        ])
        pipe.fit(X_train, y_train)

        pred = pipe.predict(X_test)
        m = {
            "mae_kes": float(mean_absolute_error(y_test, pred)),
            "r2":       float(r2_score(y_test, pred)),
            "mape":     float(np.mean(np.abs((y_test - pred) / y_test))),
        }
        metrics[name] = m

        out = config.ARTIFACTS_DIR / f"price_model_{name}.joblib"
        joblib.dump({
            "pipeline": pipe,
            "features": ALL_FEATURES,
            "metrics":  m,
            "trained_at": datetime.utcnow().isoformat(),
            "n_train":  len(X_train),
            "n_test":   len(X_test),
        }, out)
        logger.success(f"  saved → {out}")

    _print_comparison(metrics)

    # Persist the leaderboard so the dashboard can show it without retraining.
    joblib.dump(metrics, config.ARTIFACTS_DIR / "price_model_metrics.joblib")
    return metrics


def _print_comparison(metrics: dict) -> None:
    df = pd.DataFrame(metrics).T
    df["mae_kes"] = df["mae_kes"].map("{:>12,.0f}".format)
    df["r2"]      = df["r2"].map("{:.3f}".format)
    df["mape"]    = df["mape"].map("{:.1%}".format)
    logger.info("\n" + df.to_string())


def predict(payload: dict, which: str = "xgboost") -> float:
    """Predict landed_kes with the chosen model."""
    if which not in MODELS:
        raise ValueError(f"unknown model {which!r}; options: {list(MODELS)}")
    path = config.ARTIFACTS_DIR / f"price_model_{which}.joblib"
    if not path.exists():
        raise FileNotFoundError(f"no trained model at {path}; run --train first")

    bundle = joblib.load(path)
    df = pd.DataFrame([payload])
    for col in bundle["features"]:
        if col not in df.columns:
            df[col] = None
    for col in CATEGORICAL:
        df[col] = df[col].fillna("unknown").astype(str)
    df = df[bundle["features"]]
    return float(bundle["pipeline"].predict(df)[0])


def predict_all(payload: dict) -> dict[str, float]:
    """Run inference with every model that's been trained."""
    out = {}
    for name in MODELS:
        try:
            out[name] = predict(payload, which=name)
        except FileNotFoundError:
            continue
    return out


def load_metrics() -> dict | None:
    """Last saved leaderboard, or None if --train hasn't been run."""
    path = config.ARTIFACTS_DIR / "price_model_metrics.joblib"
    return joblib.load(path) if path.exists() else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--train", action="store_true")
    parser.add_argument("--predict", action="store_true")
    parser.add_argument("--which", default="xgboost",
                        choices=list(MODELS),
                        help="which model to use for --predict")
    parser.add_argument("--make")
    parser.add_argument("--model")
    parser.add_argument("--year", type=int)
    parser.add_argument("--mileage", type=int)
    parser.add_argument("--engine", type=int)
    parser.add_argument("--fuel", default="petrol")
    parser.add_argument("--body", default="sedan")
    args = parser.parse_args()

    if args.train:
        train()
    elif args.predict:
        payload = {
            "make": args.make, "model": args.model, "year": args.year,
            "mileage_km": args.mileage, "engine_cc": args.engine,
            "fuel_type": args.fuel, "body_type": args.body,
            "transmission": "auto",
            "age_years": datetime.utcnow().year - (args.year or 2020),
            "excise_bracket": "low" if (args.engine or 0) <= 1500 else "mid",
        }
        landed = predict(payload, which=args.which)
        print(f"[{args.which}] predicted landed cost: KES {landed:,.0f}")
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
