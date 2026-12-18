CREATE SCHEMA IF NOT EXISTS paper_stream;

CREATE TABLE IF NOT EXISTS paper_stream.writer_lock (
    singleton boolean PRIMARY KEY CHECK (singleton)
);
INSERT INTO paper_stream.writer_lock (singleton) VALUES (true) ON CONFLICT DO NOTHING;
LOCK TABLE paper_stream.writer_lock IN SHARE ROW EXCLUSIVE MODE;

CREATE TABLE IF NOT EXISTS paper_stream.event (
    seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source text NOT NULL CHECK (source <> ''),
    source_id text NOT NULL CHECK (source_id <> ''),
    kind text NOT NULL CHECK (kind <> ''),
    entity_key text NOT NULL CHECK (entity_key <> ''),
    session date NOT NULL,
    event_at timestamptz,
    received_at timestamptz NOT NULL,
    effective_at timestamptz GENERATED ALWAYS AS (coalesce(event_at, received_at)) STORED,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    UNIQUE (source, source_id),
    UNIQUE (source, kind, entity_key, session, seq)
);

CREATE TABLE IF NOT EXISTS paper_stream.projection (
    source text NOT NULL,
    kind text NOT NULL,
    entity_key text NOT NULL,
    session date NOT NULL,
    event_seq bigint NOT NULL,
    PRIMARY KEY (source, kind, entity_key, session),
    FOREIGN KEY (source, kind, entity_key, session, event_seq)
        REFERENCES paper_stream.event (source, kind, entity_key, session, seq)
);

CREATE TABLE IF NOT EXISTS paper_stream.snapshot (
    snapshot_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    watermark bigint NOT NULL CHECK (watermark >= 0),
    event_seqs bigint[] NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE OR REPLACE FUNCTION paper_stream.reject_mutation()
RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = '55000';
END;
$$;

DROP TRIGGER IF EXISTS event_append_only ON paper_stream.event;
CREATE TRIGGER event_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON paper_stream.event
    FOR EACH STATEMENT EXECUTE FUNCTION paper_stream.reject_mutation();

DROP TRIGGER IF EXISTS snapshot_append_only ON paper_stream.snapshot;
CREATE TRIGGER snapshot_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON paper_stream.snapshot
    FOR EACH STATEMENT EXECUTE FUNCTION paper_stream.reject_mutation();

GRANT USAGE ON SCHEMA paper_stream TO saix_reader;
GRANT SELECT ON paper_stream.event, paper_stream.projection, paper_stream.snapshot TO saix_reader;
