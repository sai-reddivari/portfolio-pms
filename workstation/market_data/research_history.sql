CREATE TABLE IF NOT EXISTS history.series (
    series_id TEXT PRIMARY KEY NOT NULL, instrument_id INTEGER NOT NULL UNIQUE,
    symbol TEXT NOT NULL, provider TEXT NOT NULL, price_basis TEXT NOT NULL, units TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history.capture (
    capture_id INTEGER PRIMARY KEY, source_ref TEXT NOT NULL, sha256 TEXT NOT NULL,
    vintage TEXT NOT NULL CHECK (vintage IN ('archive','extension')), fetched_at TEXT,
    UNIQUE(source_ref,sha256)
);
CREATE TABLE IF NOT EXISTS history.observation (
    series_id TEXT NOT NULL REFERENCES series, session TEXT NOT NULL,
    close REAL NOT NULL CHECK (close > 0), source_field TEXT NOT NULL,
    capture_id INTEGER NOT NULL REFERENCES capture, PRIMARY KEY(series_id,session,capture_id)
);
-- Preserve the original forecast inputs when the vendor has revised the overlap date.
CREATE VIEW IF NOT EXISTS history.research_closes AS
SELECT instrument_id,symbol,series_id,session,close,provider,source_field,units,
       price_basis,vintage,fetched_at,source_ref,sha256
FROM (
    SELECT s.*,o.session,o.close,o.source_field,c.vintage,c.fetched_at,c.source_ref,c.sha256,
           row_number() OVER (PARTITION BY s.series_id,o.session
                              ORDER BY (c.vintage='archive') DESC,c.fetched_at DESC,c.capture_id DESC) AS priority
    FROM observation o JOIN series s USING (series_id) JOIN capture c USING (capture_id)
) WHERE priority=1;
