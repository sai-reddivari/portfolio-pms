CREATE TABLE IF NOT EXISTS paper_book.paper_ticket_attempt (
    ticket_id text PRIMARY KEY,
    portfolio_id bigint NOT NULL REFERENCES paper_book.portfolio,
    instrument_ticker text NOT NULL,
    request jsonb NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('OBSERVING','CAPTURED','BOOKED','UNFILLED','PENDING')),
    observed_at timestamptz NOT NULL,
    evidence jsonb NOT NULL,
    reason text,
    booking_id bigint UNIQUE REFERENCES paper_book.booking,
    CHECK ((outcome='BOOKED') = (booking_id IS NOT NULL))
);
GRANT SELECT ON paper_book.paper_ticket_attempt TO saix_reader;
CREATE TABLE IF NOT EXISTS paper_market.binary_quote (
    instrument_id bigint NOT NULL REFERENCES paper_market.instrument,
    observed_at timestamptz NOT NULL, yes_bid numeric, yes_ask numeric,
    CHECK (yes_bid BETWEEN 0 AND 1 AND yes_ask BETWEEN 0 AND 1 AND yes_bid<=yes_ask),
    PRIMARY KEY(instrument_id,observed_at)
);
CREATE TABLE IF NOT EXISTS paper_book.perp_fill (
    booking_id bigint PRIMARY KEY REFERENCES paper_book.booking,
    instrument_id bigint NOT NULL, ticker text NOT NULL, signed_quantity numeric NOT NULL CHECK(signed_quantity<>0),
    price numeric NOT NULL CHECK(price>0), fee numeric NOT NULL CHECK(fee>=0), target_leverage numeric NOT NULL CHECK(target_leverage>=1),
    posted_collateral numeric NOT NULL CHECK(posted_collateral>0), estimated_initial_margin numeric NOT NULL CHECK(estimated_initial_margin>0),
    estimated_maintenance_margin numeric NOT NULL CHECK(estimated_maintenance_margin>0),
    contract_size numeric NOT NULL CHECK(contract_size>0), underlying_multiplier numeric NOT NULL CHECK(underlying_multiplier>0), underlying_ticker text NOT NULL,
    opened_at timestamptz NOT NULL, funding_due_at timestamptz NOT NULL,
    fee_rate numeric NOT NULL CHECK(fee_rate>=0), fee_basis text NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_market.perp_mark (
    instrument_id bigint NOT NULL, observed_at timestamptz NOT NULL, mark numeric NOT NULL CHECK(mark>0), mark_basis text NOT NULL,
    PRIMARY KEY(instrument_id,observed_at)
);
CREATE TABLE IF NOT EXISTS paper_book.perp_funding (
    booking_id bigint PRIMARY KEY REFERENCES paper_book.booking,
    opening_booking_id bigint NOT NULL REFERENCES paper_book.perp_fill,
    funding_time timestamptz NOT NULL, rate numeric NOT NULL, mark_price numeric NOT NULL CHECK(mark_price>0),
    amount numeric NOT NULL, UNIQUE(opening_booking_id,funding_time)
);
CREATE OR REPLACE TRIGGER preserve_perp_fill BEFORE UPDATE OR DELETE OR TRUNCATE ON paper_book.perp_fill
    FOR EACH STATEMENT EXECUTE FUNCTION paper_book.reject_ledger_edit();
CREATE OR REPLACE TRIGGER preserve_perp_funding BEFORE UPDATE OR DELETE OR TRUNCATE ON paper_book.perp_funding
    FOR EACH STATEMENT EXECUTE FUNCTION paper_book.reject_ledger_edit();
ALTER TABLE paper_book.cash_entry DROP CONSTRAINT IF EXISTS cash_entry_kind_check;
ALTER TABLE paper_book.cash_entry ADD CONSTRAINT cash_entry_kind_check CHECK(
    kind IN ('FUNDING','PRINCIPAL','FEE','DIVIDEND','REDEMPTION_PAYMENT','TRANSFER','PERP_FUNDING'));
GRANT SELECT ON paper_market.binary_quote,paper_book.perp_fill,paper_market.perp_mark,paper_book.perp_funding TO saix_reader;

ALTER TABLE paper_book.paper_ticket_attempt DROP CONSTRAINT IF EXISTS paper_ticket_attempt_outcome_check;
ALTER TABLE paper_book.paper_ticket_attempt ADD CONSTRAINT paper_ticket_attempt_outcome_check
    CHECK(outcome IN ('OBSERVING','CAPTURED','BOOKED','UNFILLED','PENDING'));
