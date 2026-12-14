-- Original notebook and SAIX readers expect these five columns.
CREATE VIEW IF NOT EXISTS closing_prices AS
SELECT instrument_id,session AS price_date,close AS price,provider AS price_source,currency
FROM daily_price_data WHERE price_basis='AS_TRADED';

CREATE TRIGGER IF NOT EXISTS closing_prices_insert INSTEAD OF INSERT ON closing_prices
BEGIN
    INSERT INTO daily_price_data
        (instrument_id,symbol,session,provider,price_basis,close,currency,units,endpoint,retrieved_at)
    VALUES (NEW.instrument_id,(SELECT provider_symbol FROM securities WHERE instrument_id=NEW.instrument_id),
            NEW.price_date,NEW.price_source,'AS_TRADED',NEW.price,
            coalesce(NEW.currency,(SELECT currency FROM securities WHERE instrument_id=NEW.instrument_id)),
            'USD per share','legacy close input',strftime('%Y-%m-%dT%H:%M:%fZ','now'));
END;
