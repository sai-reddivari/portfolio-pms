CREATE SCHEMA IF NOT EXISTS paper_pm;

CREATE TABLE IF NOT EXISTS paper_pm.agent (
    portfolio_id bigint NOT NULL REFERENCES paper_book.portfolio,
    agent_key text NOT NULL,
    name text NOT NULL,
    role text NOT NULL CHECK (role IN ('core_pm', 'total_fund_pm', 'overlay_analyst', 'head_of_overlay')),
    remit text NOT NULL,
    PRIMARY KEY (portfolio_id, agent_key)
);

-- Virtual research mandates attach to booked strategies without creating accounting sleeves.
CREATE TABLE IF NOT EXISTS paper_pm.mandate (
    portfolio_id bigint NOT NULL,
    strategy_id bigint NOT NULL,
    sub_strategy text NOT NULL,
    agent_key text NOT NULL,
    remit text NOT NULL,
    PRIMARY KEY (portfolio_id, strategy_id, sub_strategy),
    UNIQUE (portfolio_id, agent_key, strategy_id, sub_strategy),
    FOREIGN KEY (portfolio_id, strategy_id) REFERENCES paper_book.strategy (portfolio_id, strategy_id),
    FOREIGN KEY (portfolio_id, agent_key) REFERENCES paper_pm.agent (portfolio_id, agent_key)
);

CREATE TABLE IF NOT EXISTS paper_pm.decision (
    portfolio_id bigint NOT NULL,
    decision_id text NOT NULL CHECK (btrim(decision_id) <> ''),
    agent_key text NOT NULL,
    strategy_id bigint,
    sub_strategy text,
    mode text NOT NULL CHECK (mode IN ('contemporaneous', 'historical_replay')),
    decided_at timestamptz NOT NULL,
    as_of_at timestamptz NOT NULL,
    exposure_ref text NOT NULL CHECK (btrim(exposure_ref) <> ''),
    exposure_as_of timestamptz NOT NULL,
    price_ref text NOT NULL CHECK (btrim(price_ref) <> ''),
    price_as_of timestamptz NOT NULL,
    thesis text NOT NULL CHECK (btrim(thesis) <> ''),
    decision jsonb NOT NULL CHECK (jsonb_typeof(decision) = 'object' AND decision <> '{}'::jsonb),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (portfolio_id, decision_id),
    FOREIGN KEY (portfolio_id, agent_key) REFERENCES paper_pm.agent (portfolio_id, agent_key),
    FOREIGN KEY (portfolio_id, agent_key, strategy_id, sub_strategy)
        REFERENCES paper_pm.mandate (portfolio_id, agent_key, strategy_id, sub_strategy),
    CHECK ((strategy_id IS NULL) = (sub_strategy IS NULL)),
    CHECK (exposure_as_of <= as_of_at AND price_as_of <= as_of_at),
    CHECK (as_of_at <= decided_at AND decided_at <= recorded_at),
    CHECK (mode <> 'historical_replay' OR as_of_at < decided_at)
);

CREATE INDEX IF NOT EXISTS pm_decision_recent
    ON paper_pm.decision (portfolio_id, agent_key, mode, decided_at DESC, recorded_at DESC, decision_id DESC);

CREATE OR REPLACE FUNCTION paper_pm.reject_decision_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'paper_pm decision memory is append-only' USING ERRCODE = '55000';
END;
$$;

DROP TRIGGER IF EXISTS decision_append_only ON paper_pm.decision;
CREATE TRIGGER decision_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON paper_pm.decision
    FOR EACH STATEMENT EXECUTE FUNCTION paper_pm.reject_decision_mutation();

CREATE OR REPLACE VIEW paper_pm.mandate_directory AS
SELECT m.portfolio_id, m.agent_key, s.name AS strategy, m.sub_strategy, m.remit
FROM paper_pm.mandate m
JOIN paper_book.strategy s USING (portfolio_id, strategy_id);

CREATE OR REPLACE VIEW paper_pm.decision_log AS
SELECT d.portfolio_id, d.decision_id, d.agent_key, s.name AS strategy, d.sub_strategy,
       d.mode, d.decided_at, d.as_of_at, d.exposure_ref, d.exposure_as_of,
       d.price_ref, d.price_as_of, d.thesis, d.decision, d.recorded_at
FROM paper_pm.decision d
LEFT JOIN paper_book.strategy s USING (portfolio_id, strategy_id);

GRANT USAGE ON SCHEMA paper_pm TO saix_reader;
GRANT SELECT ON paper_pm.agent, paper_pm.mandate, paper_pm.decision,
    paper_pm.mandate_directory, paper_pm.decision_log TO saix_reader;
