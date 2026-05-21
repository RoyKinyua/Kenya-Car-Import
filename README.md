# Kenya Car Import

Track used-car listings from Japanese exporters (BeForward, AAA Japan, JCT),
compute landed cost into Kenya (KRA duties + shipping), store in Postgres,
view in Streamlit. Optional: train a price prediction model on the data.

## Layout

```
kenya-car-import/
├── config.py        # env loading, constants
├── schema.sql       # database tables + view
├── db.py            # postgres connection + writes
├── scrapers/        # one file per source
├── pricing.py       # KRA duty calculator
├── pipeline.py      # raw JSONL → normalize → enrich → price → dedupe → db
├── price_model.py   # LightGBM train + predict (optional)
└── app.py           # Streamlit UI
```

## Setup

### 1. Postgres

Local Postgres on port 5432, password `postgres`, database `cars`.
Easiest with Docker:

```bash
docker run -d --name cars-pg ^
    -e POSTGRES_PASSWORD=postgres ^
    -e POSTGRES_DB=cars ^
    -p 5432:5432 postgres:16
```

(Windows cmd; on PowerShell use `` ` `` instead of `^`; on macOS/Linux use `\`.)

### 2. Python

```bash
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # macOS/Linux

pip install -r requirements.txt
copy .env.example .env         # Windows; `cp` on macOS/Linux
```

### 3. Initialize the database

```bash
python -c "from db import init_db; init_db()"
```

### 4. Use it

```bash
# scrape (one source at a time, --pages controls how many index pages to walk)
python -m scrapers.beforward --pages 5

# process everything in data/raw/ and insert into Postgres
python pipeline.py

# view the dashboard
streamlit run app.py

# optional: train the price model once you have a few hundred rows
python price_model.py --train
```

## Notes

- The KRA duty rates in `pricing.py` (import 25%, VAT 16%, excise by engine
  size, etc.) reflect recent published rates. Verify against the current
  Finance Act before quoting clients — rates change every budget cycle.
- The scraper CSS selectors in `scrapers/*.py` are placeholders. Inspect
  the live sites and update before running for real.
- Without a KRA CRSP table, customs value falls back to `FOB × 1.15`,
  which under-estimates duty. Drop a real `kra_crsp.csv` next to
  `schema.sql` to fix.
