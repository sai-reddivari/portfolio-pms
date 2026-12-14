CREATE TABLE IF NOT EXISTS paper_book.saix_run (
    portfolio_id bigint PRIMARY KEY REFERENCES paper_book.portfolio,
    account_id bigint NOT NULL,
    sleeve_id bigint NOT NULL,
    legal_entity_id bigint NOT NULL,
    benchmark_id text NOT NULL,
    reference_date date NOT NULL,
    cutoff_date date NOT NULL,
    decision_report jsonb NOT NULL,
    FOREIGN KEY (portfolio_id, account_id) REFERENCES paper_book.account(portfolio_id, account_id),
    FOREIGN KEY (portfolio_id, sleeve_id) REFERENCES paper_book.sleeve(portfolio_id, sleeve_id)
);
CREATE TABLE IF NOT EXISTS paper_book.saix_benchmark_member (
    portfolio_id bigint REFERENCES paper_book.saix_run,
    instrument_id bigint REFERENCES paper_book.listed_instrument,
    reference_shares integer NOT NULL CHECK(reference_shares>0),
    reference_close numeric NOT NULL CHECK(reference_close>0),
    PRIMARY KEY (portfolio_id,instrument_id)
);
CREATE TABLE IF NOT EXISTS paper_book.saix_capital (
    booking_id bigint PRIMARY KEY REFERENCES paper_book.booking,
    kind text NOT NULL CHECK(kind IN ('seed','subscription','redemption','redemption_payment')),
    effective_at timestamptz NOT NULL,
    fund_shares_delta integer NOT NULL,
    payable_delta numeric NOT NULL,
    nav_per_share numeric,
    cash_requested numeric,
    cash_returned numeric
);
CREATE TABLE IF NOT EXISTS paper_book.saix_fill_detail (
    booking_id bigint PRIMARY KEY REFERENCES paper_book.listed_fill,
    order_id text NOT NULL,
    effective_at timestamptz NOT NULL,
    settle_on date NOT NULL,
    fee_breakdown jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_book.saix_eod (
    portfolio_id bigint REFERENCES paper_book.saix_run,
    session date NOT NULL,
    snapshot jsonb NOT NULL,
    PRIMARY KEY (portfolio_id,session)
);
GRANT SELECT ON paper_book.saix_run,paper_book.saix_benchmark_member,paper_book.saix_capital,
    paper_book.saix_fill_detail,paper_book.saix_eod TO saix_reader;
