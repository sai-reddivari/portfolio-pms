CREATE TABLE IF NOT EXISTS paper_book.benchmark (
    slug text PRIMARY KEY, name text NOT NULL UNIQUE, level_symbol text UNIQUE, methodology text NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_book.benchmark_eligibility (
    portfolio_id bigint NOT NULL REFERENCES paper_book.portfolio,
    slug text NOT NULL REFERENCES paper_book.benchmark, purpose text NOT NULL CHECK (purpose IN ('Comparison','Tracking')),
    effective_from date NOT NULL, effective_to date CHECK (effective_to >= effective_from),
    PRIMARY KEY (portfolio_id, slug, purpose, effective_from)
);
GRANT SELECT ON paper_book.benchmark,paper_book.benchmark_eligibility TO saix_reader;


CREATE OR REPLACE VIEW paper_book.saix_basket_prices AS
    SELECT m.instrument_id,m.symbol,m.name,m.reference_shares,p.session,p.close AS price,
           coalesce(p.currency,'USD') AS currency,p.provider AS source,
           m.reference_shares*p.close AS value,
           m.reference_shares*p.close / sum(m.reference_shares*p.close) OVER (PARTITION BY p.session) AS weight,
           count(*) OVER (PARTITION BY p.session) AS priced_members
    FROM public.benchmark_member m JOIN paper_ref.resolved_price p USING(instrument_id)
    WHERE p.session >= m.reference_date AND p.close IS NOT NULL;
GRANT SELECT ON paper_book.saix_basket_prices TO saix_reader;
