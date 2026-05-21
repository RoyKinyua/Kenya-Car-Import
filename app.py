from __future__ import annotations

import traceback

import pandas as pd
import plotly.express as px
import streamlit as st

import db
import pricing
import price_model

st.set_page_config(page_title="Kenya Car Import", page_icon="CAR", layout="wide")


@st.cache_data(ttl=300)
def load_listings():
    try:
        return db.read_current_listings()
    except Exception as e:
        st.error(f"DB read failed: {e}")
        return pd.DataFrame()


page = st.sidebar.radio(
    "Section",
    ("Market overview", "Duty calculator", "Price prediction"),
)


if page == "Market overview":
    st.title("Market Overview")
    try:
        df = load_listings()
        if df.empty:
            st.warning("No data yet. Run a scraper and pipeline.py first.")
            st.stop()

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Listings", f"{len(df):,}")
        c2.metric("Unique makes", df["make"].nunique())
        landed = df["landed_kes"].dropna()
        c3.metric("Median landed",
                  f"KES {landed.median():,.0f}" if len(landed) else "-")
        eligible = df["kra_eligible"].fillna(False).astype(bool)
        c4.metric("KRA-eligible", f"{int(eligible.sum()):,}")

        with st.expander("Filters"):
            makes = st.multiselect("Make", sorted(df["make"].dropna().unique()))
            max_m = float(df["landed_kes"].max() / 1e6)
            max_budget = st.slider("Max landed (KES, millions)",
                                   0.0, max(max_m, 0.1), min(5.0, max_m))

        f = df.copy()
        if makes:
            f = f[f["make"].isin(makes)]
        f = f[f["landed_kes"] <= max_budget * 1e6]

        st.subheader("Landed cost distribution")
        if not f.empty:
            st.plotly_chart(
                px.histogram(f, x="landed_kes", nbins=40,
                             labels={"landed_kes": "Landed (KES)"}),
                width="stretch",
            )
        else:
            st.info("No listings match the current filters.")

        st.subheader("Top makes")
        if not f.empty:
            st.bar_chart(f["make"].value_counts().head(15))

        st.subheader("Listings")
        cols = ["make", "model", "year", "mileage_km", "fuel_type",
                "price_fob_usd", "landed_kes", "url"]
        st.dataframe(
            f[[c for c in cols if c in f.columns]].head(200),
            width="stretch",
        )
    except Exception as e:
        st.error(f"Crash: {type(e).__name__}: {e}")
        st.code(traceback.format_exc())


elif page == "Duty calculator":
    st.title("Landed-cost quote (KRA duty calculator)")
    st.caption("Computes CIF -> duty -> excise -> VAT -> IDF -> RDL -> shipping -> landed.")

    c1, c2, c3 = st.columns(3)
    with c1:
        make = st.text_input("Make", "Toyota")
        model = st.text_input("Model", "Corolla Axio")
    with c2:
        year = st.number_input("Year", 2010, 2030, 2018)
        engine_cc = st.number_input("Engine (cc)", 660, 6000, 1500, step=50)
    with c3:
        fuel = st.selectbox("Fuel", ["petrol", "diesel", "hybrid", "ev"])
        body = st.selectbox("Body", ["sedan", "hatchback", "suv", "wagon", "van", "truck"])

    price_fob = st.number_input("FOB price (USD)", 500, 100000, 5500, step=100)

    if st.button("Calculate", type="primary"):
        result = pricing.compute_landed(
            make=make, model=model, year=int(year),
            engine_cc=int(engine_cc), fuel_type=fuel,
            body_type=body, price_fob_usd=float(price_fob),
        )
        d = result.as_dict()
        bracket = pricing.excise_bracket(fuel, int(engine_cc))

        st.success(f"Estimated landed cost: KES {d['landed_kes']:,.0f}")

        breakdown = pd.DataFrame([
            ("Customs value", d["customs_kes"]),
            ("Import duty (25%)", d["import_duty_kes"]),
            (f"Excise ({bracket})", d["excise_kes"]),
            ("VAT (16%)", d["vat_kes"]),
            ("IDF (3.5%)", d["idf_kes"]),
            ("RDL (2%)", d["rdl_kes"]),
            ("Shipping", d["shipping_kes"]),
            ("Clearance + reg.", d["clearance_kes"]),
            ("LANDED", d["landed_kes"]),
        ], columns=["Component", "KES"])
        st.table(breakdown.assign(KES=lambda x: x["KES"].map("{:,.0f}".format)))


elif page == "Price prediction":
    st.title("Price prediction")
    st.caption("Three models trained on past listings.")

    metrics = price_model.load_metrics()
    if metrics is None:
        st.warning("No models trained yet. Run: python price_model.py --train")
        st.stop()

    st.subheader("Model leaderboard (test set)")
    leaderboard = pd.DataFrame(metrics).T
    leaderboard = leaderboard.assign(
        mae_kes=lambda d: d["mae_kes"].map("{:,.0f}".format),
        r2=lambda d: d["r2"].map("{:.3f}".format),
        mape=lambda d: d["mape"].map("{:.1%}".format),
    ).rename(columns={"mae_kes": "MAE (KES)", "r2": "R2", "mape": "MAPE"})
    st.dataframe(leaderboard, width="stretch")

    st.subheader("Predict for a specific car")
    c1, c2, c3 = st.columns(3)
    with c1:
        make = st.text_input("Make", "Toyota", key="pp_make")
        model_in = st.text_input("Model", "Corolla Axio", key="pp_model")
    with c2:
        year = st.number_input("Year", 2010, 2030, 2018, key="pp_year")
        mileage = st.number_input("Mileage (km)", 0, 500000, 60000,
                                  step=1000, key="pp_mileage")
    with c3:
        engine = st.number_input("Engine (cc)", 660, 6000, 1500,
                                 step=50, key="pp_engine")
        fuel = st.selectbox("Fuel", ["petrol", "diesel", "hybrid", "ev"],
                            key="pp_fuel")

    if st.button("Predict", type="primary"):
        payload = {
            "make": make, "model": model_in, "year": int(year),
            "mileage_km": int(mileage), "engine_cc": int(engine),
            "fuel_type": fuel, "body_type": "sedan",
            "transmission": "auto",
            "age_years": 2026 - int(year),
            "excise_bracket": pricing.excise_bracket(fuel, int(engine)),
        }
        preds = price_model.predict_all(payload)
        if not preds:
            st.error("No trained models found in artifacts/.")
        else:
            cols = st.columns(len(preds))
            for col, (name, val) in zip(cols, preds.items()):
                col.metric(name.title(), f"KES {val:,.0f}")
