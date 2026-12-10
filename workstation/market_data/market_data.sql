CREATE SCHEMA IF NOT EXISTS paper_market;

-- IDs match the workshop security master. Market terms are independent of fills.
CREATE TABLE IF NOT EXISTS paper_market.instrument (
    instrument_id bigint PRIMARY KEY,
    ticker text UNIQUE NOT NULL,
    series_ticker text NOT NULL,
    event_ticker text NOT NULL,
    title text NOT NULL,
    rules text NOT NULL,
    opens_at timestamptz NOT NULL,
    closes_at timestamptz NOT NULL,
    payout_usd numeric NOT NULL CHECK (payout_usd = 1)
);

-- A retry only locks a job with the same instrument and cutoff.
CREATE TABLE IF NOT EXISTS paper_market.history_request (
    instrument_id bigint REFERENCES paper_market.instrument,
    through_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','complete','failed')),
    attempts integer NOT NULL DEFAULT 0,
    row_count integer,
    last_error text,
    finished_at timestamptz,
    PRIMARY KEY (instrument_id, through_at)
);

CREATE TABLE IF NOT EXISTS paper_market.daily_bar (
    instrument_id bigint NOT NULL REFERENCES paper_market.instrument,
    period_end timestamptz NOT NULL,
    revision integer NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    yes_bid numeric CHECK (yes_bid BETWEEN 0 AND 1),
    yes_ask numeric CHECK (yes_ask BETWEEN 0 AND 1),
    last_trade numeric CHECK (last_trade BETWEEN 0 AND 1),
    volume numeric CHECK (volume >= 0),
    PRIMARY KEY (instrument_id, period_end, revision)
);

CREATE OR REPLACE VIEW paper_market.latest_daily_bars AS
SELECT DISTINCT ON (instrument_id, period_end) *
FROM paper_market.daily_bar ORDER BY instrument_id, period_end, revision DESC;

GRANT USAGE ON SCHEMA paper_market TO saix_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA paper_market TO saix_reader;
