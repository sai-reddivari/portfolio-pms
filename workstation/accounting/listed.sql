CREATE TABLE IF NOT EXISTS paper_book.listed_instrument (
    instrument_id bigint PRIMARY KEY, symbol text NOT NULL UNIQUE, name text NOT NULL,
    subtype text NOT NULL, UNIQUE(instrument_id,symbol)
);
CREATE TABLE IF NOT EXISTS paper_book.listed_fill (
    booking_id bigint PRIMARY KEY REFERENCES paper_book.booking,
    instrument_id bigint NOT NULL, symbol text NOT NULL, quantity bigint NOT NULL CHECK(quantity<>0),
    price numeric NOT NULL CHECK(price>0),fee numeric NOT NULL CHECK(fee>=0),price_source text NOT NULL,
    FOREIGN KEY(instrument_id,symbol) REFERENCES paper_book.listed_instrument(instrument_id,symbol)
);
CREATE OR REPLACE TRIGGER preserve_listed_fill BEFORE UPDATE OR DELETE OR TRUNCATE ON paper_book.listed_fill
    FOR EACH STATEMENT EXECUTE FUNCTION paper_book.reject_ledger_edit();
ALTER TABLE paper_book.cash_entry DROP CONSTRAINT IF EXISTS cash_entry_kind_check;
ALTER TABLE paper_book.cash_entry ADD CONSTRAINT cash_entry_kind_check
    CHECK(kind IN ('FUNDING','PRINCIPAL','FEE','DIVIDEND','REDEMPTION_PAYMENT'));
GRANT SELECT ON paper_book.listed_fill,paper_book.listed_instrument TO saix_reader;
