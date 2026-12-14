CREATE OR REPLACE VIEW paper_ref.perp_directory AS
SELECT DISTINCT ON (f.instrument_id) f.instrument_id,f.ticker,coalesce(a.evidence->'market'->>'title',f.ticker) AS title,
  CASE a.evidence->'market'->>'asset_class'
     WHEN 'Equities' THEN 'KALSHI_EQUITY_PERPETUAL' WHEN 'Indices' THEN 'KALSHI_INDEX_PERPETUAL'
     WHEN 'Crypto' THEN 'KALSHI_CRYPTO_PERPETUAL' ELSE 'UNCLASSIFIED' END AS subtype
FROM paper_book.perp_fill f LEFT JOIN paper_book.paper_ticket_attempt a USING(booking_id)
ORDER BY f.instrument_id,f.opened_at DESC,f.booking_id DESC;
CREATE OR REPLACE VIEW paper_ref.perp_observation AS SELECT instrument_id,observed_at,mark,mark_basis FROM paper_market.perp_mark;
GRANT SELECT ON paper_ref.perp_directory,paper_ref.perp_observation TO saix_reader;
