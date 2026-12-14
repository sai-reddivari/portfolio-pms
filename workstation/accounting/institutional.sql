CREATE TABLE IF NOT EXISTS paper_book.sleeve_allocation (
    sleeve_id bigint PRIMARY KEY REFERENCES paper_book.sleeve, opening_capital numeric NOT NULL CHECK(opening_capital>0)
);
CREATE TABLE IF NOT EXISTS paper_book.listed_action (
    booking_id bigint PRIMARY KEY REFERENCES paper_book.booking, instrument_id bigint NOT NULL REFERENCES paper_book.listed_instrument,
    vendor_event_id text NOT NULL, phase text NOT NULL CHECK(phase IN ('EX','PAY','SPLIT')),
    amount numeric NOT NULL, quantity_before numeric NOT NULL, quantity_after numeric NOT NULL,
    pay_date date
);
CREATE OR REPLACE TRIGGER preserve_listed_action BEFORE UPDATE OR DELETE OR TRUNCATE ON paper_book.listed_action
    FOR EACH STATEMENT EXECUTE FUNCTION paper_book.reject_ledger_edit();
CREATE TABLE IF NOT EXISTS paper_book.institutional_eod (
    sleeve_id bigint NOT NULL REFERENCES paper_book.sleeve, session date NOT NULL,
    cash numeric NOT NULL, receivable numeric NOT NULL, market_value numeric NOT NULL,
    nav numeric NOT NULL, pnl numeric NOT NULL, realized numeric NOT NULL, unrealized numeric NOT NULL,
    income numeric NOT NULL, PRIMARY KEY(sleeve_id,session)
);
CREATE TABLE IF NOT EXISTS paper_book.institutional_holding_eod (
    sleeve_id bigint NOT NULL, session date NOT NULL, instrument_id bigint NOT NULL REFERENCES paper_book.listed_instrument,
    quantity numeric NOT NULL, basis numeric NOT NULL, close numeric NOT NULL, market_value numeric NOT NULL,
    pnl numeric NOT NULL, PRIMARY KEY(sleeve_id,session,instrument_id),
    FOREIGN KEY(sleeve_id,session) REFERENCES paper_book.institutional_eod
);
GRANT SELECT ON paper_book.sleeve_allocation,paper_book.listed_action,paper_book.institutional_eod,
      paper_book.institutional_holding_eod TO saix_reader;

-- Daily accounting stays available after a position closes or pays a late dividend.
CREATE TABLE IF NOT EXISTS paper_book.position_performance_eod (
    portfolio_id bigint NOT NULL, account_id bigint NOT NULL, sleeve_id bigint NOT NULL,
    instrument_id bigint NOT NULL REFERENCES paper_book.listed_instrument,
    session date NOT NULL, quantity numeric NOT NULL, basis numeric NOT NULL,
    close numeric, market_value numeric NOT NULL, realized_pnl numeric NOT NULL,
    unrealized_pnl numeric NOT NULL, accrued_dividend numeric NOT NULL, paid_dividend numeric NOT NULL,
    itd_pnl numeric NOT NULL, daily_pnl numeric NOT NULL, mtd_pnl numeric NOT NULL,
    PRIMARY KEY(portfolio_id,account_id,sleeve_id,instrument_id,session),
    FOREIGN KEY(portfolio_id,account_id) REFERENCES paper_book.account(portfolio_id,account_id),
    FOREIGN KEY(portfolio_id,sleeve_id) REFERENCES paper_book.sleeve(portfolio_id,sleeve_id)
);
GRANT SELECT ON paper_book.position_performance_eod TO saix_reader;
