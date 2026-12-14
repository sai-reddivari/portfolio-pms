-- Field-level source definitions. Availability describes a rule, not an observed timestamp.
CREATE TABLE IF NOT EXISTS instrument_price_series (
    series_id TEXT PRIMARY KEY NOT NULL,
    instrument_id INTEGER NOT NULL REFERENCES securities(instrument_id),
    provider TEXT NOT NULL,
    vendor_id TEXT NOT NULL,
    field TEXT NOT NULL,
    fallback_field TEXT,
    units TEXT NOT NULL,
    price_basis TEXT NOT NULL,
    frequency TEXT NOT NULL,
    native_calendar TEXT NOT NULL,
    availability_rule TEXT NOT NULL,
    revision_vintage TEXT NOT NULL,
    research_use TEXT NOT NULL,
    is_research_default INTEGER NOT NULL CHECK (is_research_default IN (0, 1)),
    UNIQUE (provider, vendor_id, field)
);

CREATE UNIQUE INDEX IF NOT EXISTS one_research_mark_per_instrument
    ON instrument_price_series(instrument_id) WHERE is_research_default = 1;

CREATE VIEW IF NOT EXISTS research_price_defaults AS
    SELECT s.name, p.* FROM instrument_price_series p JOIN securities s USING (instrument_id)
    WHERE p.is_research_default = 1;

-- Counts are a snapshot of the local canonical private database. No licensed bars are copied.
CREATE TABLE IF NOT EXISTS daily_price_coverage (
    instrument_id INTEGER NOT NULL REFERENCES securities(instrument_id),
    provider TEXT NOT NULL, price_basis TEXT NOT NULL, sessions INTEGER NOT NULL CHECK(sessions > 0),
    first_session TEXT NOT NULL, last_session TEXT NOT NULL, checked_at TEXT NOT NULL,
    PRIMARY KEY(instrument_id,provider,price_basis)
);
DROP VIEW IF EXISTS price_coverage;
CREATE VIEW price_coverage AS
WITH local_closes AS (
    SELECT instrument_id,count(*) AS observations,count(DISTINCT price_date) AS sessions,
           min(price_date) AS first_session,max(price_date) AS last_session,
           group_concat(DISTINCT price_source) AS providers
    FROM closing_prices GROUP BY instrument_id
), feed_counts AS (
    SELECT instrument_id,count(*) AS field_count
    FROM instrument_price_series GROUP BY instrument_id
)
SELECT s.instrument_id,s.provider_symbol AS symbol,s.name,s.instrument_subtype,
       CASE WHEN h.sessions > 0 THEN 'Daily price data available'
            WHEN c.observations > 0 THEN 'SQLite closes available'
            WHEN s.reference_source='KALSHI' AND s.instrument_subtype='KALSHI_BINARY'
                THEN 'Check PostgreSQL daily bars'
            WHEN f.field_count > 0 THEN 'Configured; no SQLite closes'
            ELSE 'No SQLite closes or research feed' END AS coverage_status,
       coalesce(c.observations,0) AS sqlite_close_rows,coalesce(c.sessions,0) AS sqlite_sessions,
       c.first_session AS sqlite_first_session,c.last_session AS sqlite_last_session,
       c.providers AS sqlite_price_sources,coalesce(f.field_count,0) AS research_field_count,
       d.series_id AS research_default_series,d.provider AS research_default_provider,
       d.field AS research_default_field,h.sessions AS private_history_sessions,
       h.first_session AS private_first_session,h.last_session AS private_last_session,
       h.checked_at AS private_coverage_checked_at,h.price_basis AS private_price_basis
FROM securities AS s
LEFT JOIN local_closes AS c USING(instrument_id)
LEFT JOIN feed_counts AS f USING(instrument_id)
LEFT JOIN research_price_defaults AS d USING(instrument_id)
LEFT JOIN daily_price_coverage AS h ON h.instrument_id=s.instrument_id AND h.provider=s.reference_source
     AND h.price_basis=CASE s.instrument_subtype WHEN 'FX_SPOT' THEN 'FX_SPOT'
                            WHEN 'INDEX' THEN 'PRICE_INDEX' ELSE 'AS_TRADED' END;
