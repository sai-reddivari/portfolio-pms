CREATE TABLE IF NOT EXISTS instrument_classes (
    instrument_subtype TEXT PRIMARY KEY NOT NULL,
    instrument_type TEXT NOT NULL
);

INSERT INTO instrument_classes (instrument_subtype, instrument_type) VALUES
    ('COMMON_STOCK', 'EQUITY'), ('EQUITY_ETF', 'EQUITY'),
    ('BOND_ETF', 'FIXED_INCOME'), ('GOLD_TRUST', 'COMMODITY'),
    ('KALSHI_BINARY', 'EVENT_CONTRACT'), ('INDEX', 'INDEX'), ('FX_SPOT', 'FX'), ('UNCLASSIFIED', 'UNCLASSIFIED')
ON CONFLICT (instrument_subtype) DO NOTHING;

CREATE TABLE IF NOT EXISTS securities (
    instrument_id INTEGER PRIMARY KEY,
    reference_source TEXT NOT NULL,
    provider_symbol TEXT NOT NULL CHECK (length(provider_symbol) > 0),
    -- Existing equity pricing and benchmark readers use this FMP-specific alias.
    fmp_symbol TEXT GENERATED ALWAYS AS
        (CASE WHEN reference_source = 'FMP' THEN provider_symbol END) VIRTUAL,
    exchange TEXT,
    name TEXT NOT NULL,
    currency TEXT,
    quote_currency TEXT GENERATED ALWAYS AS (currency) VIRTUAL,
    base_currency TEXT,
    instrument_subtype TEXT NOT NULL DEFAULT 'UNCLASSIFIED'
        REFERENCES instrument_classes(instrument_subtype),
    setup_method TEXT NOT NULL,
    CHECK (currency IS NULL OR currency GLOB '[A-Z][A-Z][A-Z]'),
    CHECK (instrument_subtype <> 'FX_SPOT' OR
        (base_currency IS NOT NULL AND base_currency GLOB '[A-Z][A-Z][A-Z]'
         AND currency IS NOT NULL AND base_currency <> currency)),
    UNIQUE (reference_source, provider_symbol, exchange)
);

CREATE UNIQUE INDEX IF NOT EXISTS unique_unlisted_provider_symbol
    ON securities (reference_source, provider_symbol) WHERE exchange IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS unique_spot_currency_pair
    ON securities (base_currency, currency) WHERE instrument_subtype = 'FX_SPOT';

CREATE VIEW IF NOT EXISTS security_master_directory AS
    SELECT s.instrument_id, s.name, c.instrument_type, s.instrument_subtype,
           s.reference_source, s.provider_symbol, s.exchange, s.base_currency,
           s.quote_currency, s.setup_method
    FROM securities s JOIN instrument_classes c USING (instrument_subtype);
