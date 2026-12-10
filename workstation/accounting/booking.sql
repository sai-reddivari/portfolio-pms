CREATE SCHEMA IF NOT EXISTS paper_book;

CREATE TABLE IF NOT EXISTS paper_book.portfolio (
    portfolio_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text UNIQUE NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_book.account (
    account_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    portfolio_id bigint NOT NULL REFERENCES paper_book.portfolio,
    name text NOT NULL,
    currency text NOT NULL CHECK (currency = 'USD'),
    UNIQUE (portfolio_id, name),
    UNIQUE (portfolio_id, account_id)
);
CREATE TABLE IF NOT EXISTS paper_book.sleeve (
    sleeve_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    portfolio_id bigint NOT NULL REFERENCES paper_book.portfolio,
    name text NOT NULL,
    UNIQUE (portfolio_id, name),
    UNIQUE (portfolio_id, sleeve_id)
);
CREATE TABLE IF NOT EXISTS paper_book.booking (
    booking_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    portfolio_id bigint NOT NULL,
    account_id bigint NOT NULL,
    sleeve_id bigint,
    event_date date NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    source text NOT NULL,
    external_id text NOT NULL,
    request jsonb NOT NULL,
    FOREIGN KEY (portfolio_id, account_id) REFERENCES paper_book.account (portfolio_id, account_id),
    FOREIGN KEY (portfolio_id, sleeve_id) REFERENCES paper_book.sleeve (portfolio_id, sleeve_id),
    UNIQUE (account_id, source, external_id)
);
CREATE TABLE IF NOT EXISTS paper_book.cash_entry (
    cash_entry_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    booking_id bigint NOT NULL REFERENCES paper_book.booking,
    kind text NOT NULL CHECK (kind IN ('FUNDING', 'PRINCIPAL', 'FEE')),
    amount numeric NOT NULL,
    UNIQUE (booking_id, kind)
);
CREATE TABLE IF NOT EXISTS paper_book.binary_fill (
    booking_id bigint PRIMARY KEY REFERENCES paper_book.booking,
    instrument_id bigint NOT NULL REFERENCES paper_market.instrument (instrument_id),
    ticker text NOT NULL,
    action text NOT NULL CHECK (action IN ('BUY', 'SELL')),
    outcome text NOT NULL CHECK (outcome IN ('YES', 'NO')),
    quantity integer NOT NULL CHECK (quantity > 0),
    price numeric NOT NULL CHECK (price BETWEEN 0 AND 1),
    fee numeric NOT NULL CHECK (fee >= 0),
    opening_outcome text NOT NULL CHECK (opening_outcome IN ('YES','NO')),
    opening_quantity integer NOT NULL CHECK (opening_quantity BETWEEN 0 AND quantity),
    opening_basis numeric NOT NULL CHECK (opening_basis >= 0),
    price_source text NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_book.lot_close (
    closing_fill_id bigint NOT NULL REFERENCES paper_book.binary_fill,
    opening_fill_id bigint NOT NULL REFERENCES paper_book.binary_fill,
    quantity integer NOT NULL CHECK (quantity > 0),
    released_basis numeric NOT NULL CHECK (released_basis >= 0),
    PRIMARY KEY (closing_fill_id, opening_fill_id)
);

-- Corrections belong to a new auditable booking. Protect committed facts even
-- when a local maintenance connection has ordinary table-write privileges.
CREATE OR REPLACE FUNCTION paper_book.reject_ledger_edit() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'paper_book.% is append-only', TG_TABLE_NAME;
END
$$;
CREATE OR REPLACE TRIGGER preserve_booking BEFORE UPDATE OR DELETE OR TRUNCATE ON paper_book.booking
    FOR EACH STATEMENT EXECUTE FUNCTION paper_book.reject_ledger_edit();
CREATE OR REPLACE TRIGGER preserve_fill BEFORE UPDATE OR DELETE OR TRUNCATE ON paper_book.binary_fill
    FOR EACH STATEMENT EXECUTE FUNCTION paper_book.reject_ledger_edit();
CREATE OR REPLACE TRIGGER preserve_cash BEFORE UPDATE OR DELETE OR TRUNCATE ON paper_book.cash_entry
    FOR EACH STATEMENT EXECUTE FUNCTION paper_book.reject_ledger_edit();
CREATE OR REPLACE TRIGGER preserve_match BEFORE UPDATE OR DELETE OR TRUNCATE ON paper_book.lot_close
    FOR EACH STATEMENT EXECUTE FUNCTION paper_book.reject_ledger_edit();

CREATE OR REPLACE VIEW paper_book.remaining_lots AS
    SELECT b.portfolio_id,b.account_id,b.sleeve_id,f.instrument_id,
           f.ticker, f.booking_id,f.opening_outcome AS outcome,
           f.opening_quantity - COALESCE(sum(c.quantity),0) AS quantity,
           f.opening_basis - COALESCE(sum(c.released_basis),0) AS cost_basis
    FROM paper_book.binary_fill f
    JOIN paper_book.booking b USING (booking_id)
    LEFT JOIN paper_book.lot_close c ON c.opening_fill_id=f.booking_id
    GROUP BY b.portfolio_id,b.account_id,b.sleeve_id,f.booking_id
    HAVING f.opening_quantity > COALESCE(sum(c.quantity),0);
CREATE OR REPLACE VIEW paper_book.positions AS
    SELECT portfolio_id,account_id,sleeve_id,instrument_id,ticker,outcome,
           sum(quantity)::bigint AS quantity, sum(cost_basis) AS cost_basis
    FROM paper_book.remaining_lots
    GROUP BY portfolio_id,account_id,sleeve_id,instrument_id,ticker,outcome;
