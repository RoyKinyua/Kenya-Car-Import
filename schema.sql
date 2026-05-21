-- Postgres schema. Run via `python -c "from db import init_db; init_db()"`.

CREATE TABLE IF NOT EXISTS listings (
    id              BIGSERIAL PRIMARY KEY,
    source          TEXT    NOT NULL,
    source_id       TEXT    NOT NULL,
    url             TEXT    NOT NULL,
    make            TEXT    NOT NULL,
    model           TEXT    NOT NULL,
    year            INTEGER NOT NULL,
    mileage_km      INTEGER,
    engine_cc       INTEGER,
    fuel_type       TEXT,
    transmission    TEXT,
    drive           TEXT,
    body_type       TEXT,
    color           TEXT,
    price_fob_usd   DOUBLE PRECISION NOT NULL,
    location        TEXT,
    scraped_at      TIMESTAMPTZ NOT NULL,

    age_years       INTEGER,
    kra_eligible    BOOLEAN,
    excise_bracket  TEXT,
    body_class      TEXT,

    -- pricing breakdown (KES)
    customs_kes     DOUBLE PRECISION,
    import_duty_kes DOUBLE PRECISION,
    excise_kes      DOUBLE PRECISION,
    vat_kes         DOUBLE PRECISION,
    idf_kes         DOUBLE PRECISION,
    rdl_kes         DOUBLE PRECISION,
    shipping_kes    DOUBLE PRECISION,
    clearance_kes   DOUBLE PRECISION,
    landed_kes      DOUBLE PRECISION,

    cluster_id      TEXT,        -- shared across cross-source duplicates

    CONSTRAINT listings_source_unique UNIQUE (source, source_id, scraped_at)
);

CREATE INDEX IF NOT EXISTS idx_listings_make_model ON listings(make, model);
CREATE INDEX IF NOT EXISTS idx_listings_year       ON listings(year);
CREATE INDEX IF NOT EXISTS idx_listings_landed     ON listings(landed_kes);
CREATE INDEX IF NOT EXISTS idx_listings_cluster    ON listings(cluster_id);

-- "current" view = most recent scrape per dedupe cluster.
CREATE OR REPLACE VIEW current_listings AS
SELECT l.*
FROM listings l
JOIN (
    SELECT cluster_id, MAX(scraped_at) AS latest
    FROM listings
    WHERE cluster_id IS NOT NULL
    GROUP BY cluster_id
) latest_l
  ON l.cluster_id = latest_l.cluster_id
 AND l.scraped_at = latest_l.latest;
