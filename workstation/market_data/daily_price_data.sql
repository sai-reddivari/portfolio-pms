CREATE TABLE IF NOT EXISTS daily_price_data (
    instrument_id INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    session TEXT NOT NULL,
    provider TEXT NOT NULL,
    price_basis TEXT NOT NULL CHECK (price_basis IN ('AS_TRADED','ADJUSTED','FX_SPOT','PRICE_INDEX')),
    open REAL CHECK (open > 0),
    high REAL CHECK (high > 0),
    low REAL CHECK (low > 0),
    close REAL NOT NULL CHECK (close > 0),
    volume REAL CHECK (volume >= 0),
    vwap REAL CHECK (vwap > 0),
    currency TEXT,
    units TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    PRIMARY KEY (instrument_id, session, provider, price_basis)
);
CREATE INDEX IF NOT EXISTS daily_price_symbol_basis ON daily_price_data(symbol, price_basis, session);
CREATE VIEW IF NOT EXISTS daily_price_returns AS
SELECT instrument_id,symbol,session,provider,price_basis,open,close,
       close / open - 1 AS open_to_close_return,
       close / lag(close) OVER (PARTITION BY instrument_id,provider,price_basis ORDER BY session) - 1
           AS close_to_close_return
FROM daily_price_data;
