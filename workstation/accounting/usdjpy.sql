-- Cash entries are denominated in the parent account's settlement currency.
ALTER TABLE paper_book.account DROP CONSTRAINT IF EXISTS account_currency_check;
ALTER TABLE paper_book.account ADD CONSTRAINT account_currency_check CHECK (currency IN ('USD','JPY'));

CREATE TABLE IF NOT EXISTS paper_book.fx_spot_fill (
    booking_id bigint PRIMARY KEY REFERENCES paper_book.booking,
    instrument_id bigint NOT NULL REFERENCES paper_ref.instrument,
    decision_at timestamptz NOT NULL,
    filled_at timestamptz NOT NULL CHECK (filled_at > decision_at),
    usd_quantity numeric NOT NULL CHECK (usd_quantity <> 0),
    jpy_per_usd numeric NOT NULL CHECK (jpy_per_usd > 0),
    reference_jpy_per_usd numeric NOT NULL CHECK (reference_jpy_per_usd > 0),
    fee_jpy numeric NOT NULL CHECK (fee_jpy >= 0),
    price_source text NOT NULL,
    opening_booking_id bigint UNIQUE REFERENCES paper_book.fx_spot_fill,
    CHECK ((usd_quantity > 0 AND opening_booking_id IS NULL)
        OR (usd_quantity < 0 AND opening_booking_id IS NOT NULL))
);
CREATE OR REPLACE TRIGGER preserve_fx_fill BEFORE UPDATE OR DELETE OR TRUNCATE ON paper_book.fx_spot_fill
    FOR EACH STATEMENT EXECUTE FUNCTION paper_book.reject_ledger_edit();

CREATE TABLE IF NOT EXISTS paper_book.fx_replay (
    portfolio_id bigint PRIMARY KEY REFERENCES paper_book.portfolio,
    historical_account_id bigint NOT NULL UNIQUE,
    forward_account_id bigint NOT NULL UNIQUE,
    instrument_id bigint NOT NULL REFERENCES paper_ref.instrument,
    first_session date NOT NULL, last_session date NOT NULL,
    initial_fix numeric NOT NULL CHECK(initial_fix>0), final_fix numeric NOT NULL CHECK(final_fix>0),
    model text NOT NULL, threshold numeric NOT NULL CHECK(threshold BETWEEN 0 AND 1),
    provenance jsonb NOT NULL,
    CHECK(historical_account_id <> forward_account_id),
    FOREIGN KEY(portfolio_id,historical_account_id) REFERENCES paper_book.account(portfolio_id,account_id),
    FOREIGN KEY(portfolio_id,forward_account_id) REFERENCES paper_book.account(portfolio_id,account_id)
);
GRANT SELECT ON paper_book.fx_spot_fill,paper_book.fx_replay TO saix_reader;
