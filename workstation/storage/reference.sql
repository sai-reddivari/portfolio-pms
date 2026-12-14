CREATE SCHEMA IF NOT EXISTS paper_ref;

CREATE TABLE IF NOT EXISTS paper_ref.instrument_class (
    instrument_subtype text PRIMARY KEY, instrument_type text NOT NULL
);

CREATE TABLE IF NOT EXISTS paper_ref.instrument (
    instrument_id bigint PRIMARY KEY, provider_symbol text NOT NULL, name text NOT NULL,
    instrument_subtype text NOT NULL REFERENCES paper_ref.instrument_class,
    reference_source text NOT NULL, exchange text, base_currency text, quote_currency text,
    setup_method text NOT NULL, fmp_symbol text
);
CREATE INDEX IF NOT EXISTS reference_symbol ON paper_ref.instrument(provider_symbol);
DO $body$ BEGIN
 IF to_regclass('paper_ref.perp_directory') IS NULL THEN
    CREATE VIEW paper_ref.perp_directory AS SELECT NULL::bigint instrument_id,NULL::text ticker,
        NULL::text title,NULL::text subtype WHERE false;
 END IF;
 IF to_regclass('paper_ref.perp_observation') IS NULL THEN
    CREATE VIEW paper_ref.perp_observation AS SELECT NULL::bigint instrument_id,NULL::timestamptz observed_at,
        NULL::numeric mark,NULL::text mark_basis WHERE false;
 END IF;
END $body$;

CREATE OR REPLACE VIEW paper_ref.security_master AS
SELECT i.*, c.instrument_type FROM paper_ref.instrument i JOIN paper_ref.instrument_class c USING(instrument_subtype)
UNION ALL
SELECT i.instrument_id,i.ticker,i.title,'KALSHI_BINARY','KALSHI','KALSHI',NULL,'USD','VENUE_METADATA',NULL,'EVENT_CONTRACT'
FROM paper_market.instrument i WHERE NOT EXISTS
    (SELECT 1 FROM paper_ref.instrument s WHERE s.instrument_id=i.instrument_id)
UNION ALL
SELECT i.instrument_id,i.ticker,i.title,i.subtype,'KALSHI','KALSHI',NULL,'USD','PAPER_TICKET_METADATA',NULL,'FUTURE'
FROM paper_ref.perp_directory i WHERE NOT EXISTS
    (SELECT 1 FROM paper_ref.instrument s WHERE s.instrument_id=i.instrument_id);

CREATE TABLE IF NOT EXISTS paper_ref.instrument_price_series (
    series_id text PRIMARY KEY, instrument_id bigint NOT NULL REFERENCES paper_ref.instrument,
    provider text NOT NULL,vendor_id text NOT NULL,field text NOT NULL,fallback_field text,
    units text NOT NULL,price_basis text NOT NULL,frequency text NOT NULL,native_calendar text NOT NULL,
    availability_rule text NOT NULL,revision_vintage text NOT NULL,research_use text NOT NULL,
    is_research_default boolean NOT NULL
);

CREATE TABLE IF NOT EXISTS paper_ref.pricing_rule (
    instrument_subtype text NOT NULL REFERENCES paper_ref.instrument_class, currency_scope text NOT NULL, purpose text NOT NULL,
    price_basis text NOT NULL, mark_field text NOT NULL, pricing_notes text NOT NULL,
    PRIMARY KEY(instrument_subtype,currency_scope,purpose)
);
CREATE TABLE IF NOT EXISTS paper_ref.daily_price_data (
    instrument_id bigint NOT NULL REFERENCES paper_ref.instrument,session date NOT NULL,
    provider text NOT NULL,price_basis text NOT NULL,open numeric,high numeric,low numeric,close numeric NOT NULL,
    volume numeric,vwap numeric,currency text,units text NOT NULL,endpoint text NOT NULL,retrieved_at timestamptz,
    PRIMARY KEY(instrument_id,session,provider,price_basis)
);
CREATE INDEX IF NOT EXISTS reference_price_session ON paper_ref.daily_price_data(session,instrument_id);

CREATE OR REPLACE VIEW paper_ref.resolved_price AS
WITH chosen AS (
    SELECT DISTINCT ON (p.instrument_id,p.session,p.price_basis) p.*
    FROM paper_ref.daily_price_data p JOIN paper_ref.instrument s USING(instrument_id)
    ORDER BY p.instrument_id,p.session,p.price_basis,(p.provider=s.reference_source) DESC,p.retrieved_at DESC NULLS LAST,p.provider
), listed AS (
    SELECT p.instrument_id,p.session,max(p.provider) FILTER(WHERE p.price_basis<>'ADJUSTED') AS provider,
      max(p.price_basis) FILTER(WHERE p.price_basis<>'ADJUSTED') AS price_basis,
      max(p.open) FILTER(WHERE p.price_basis<>'ADJUSTED') AS open,
      max(p.high) FILTER(WHERE p.price_basis<>'ADJUSTED') AS high,
      max(p.low) FILTER(WHERE p.price_basis<>'ADJUSTED') AS low,
      max(p.close) FILTER(WHERE p.price_basis<>'ADJUSTED') AS close,
      max(p.volume) FILTER(WHERE p.price_basis<>'ADJUSTED') AS volume,
      max(p.vwap) FILTER(WHERE p.price_basis<>'ADJUSTED') AS vwap,
      max(p.open) FILTER(WHERE p.price_basis='ADJUSTED') AS adjusted_open,
      max(p.high) FILTER(WHERE p.price_basis='ADJUSTED') AS adjusted_high,
      max(p.low) FILTER(WHERE p.price_basis='ADJUSTED') AS adjusted_low,
      max(p.close) FILTER(WHERE p.price_basis='ADJUSTED') AS adjusted_close,
      max(p.provider) FILTER(WHERE p.price_basis='ADJUSTED') AS adjusted_provider,
      max(p.currency) AS currency,max(p.units) FILTER(WHERE p.price_basis<>'ADJUSTED') AS units
    FROM chosen p JOIN paper_ref.instrument s USING(instrument_id)
    LEFT JOIN LATERAL (SELECT price_basis FROM paper_ref.pricing_rule rr
        WHERE rr.instrument_subtype=s.instrument_subtype AND rr.purpose='EOD_VALUATION'
        AND rr.currency_scope IN ('*',s.quote_currency)
        ORDER BY (rr.currency_scope='*') LIMIT 1) r ON true
    WHERE p.price_basis='ADJUSTED' OR p.price_basis=r.price_basis
    GROUP BY p.instrument_id,p.session
)
SELECT p.*, null::numeric bid,null::numeric ask,null::numeric last,null::integer revision,null::numeric observed_mark,null::timestamptz observed_at,null::text observed_basis FROM listed p
UNION ALL
SELECT b.instrument_id, ((b.period_end AT TIME ZONE 'America/New_York') - interval '1 microsecond')::date,
    'KALSHI',CASE WHEN b.yes_bid<=b.yes_ask THEN 'YES_MIDPOINT' ELSE 'YES_LAST' END,
    NULL,NULL,NULL,CASE WHEN b.yes_bid<=b.yes_ask THEN (b.yes_bid+b.yes_ask)/2 ELSE b.last_trade END,
    b.volume,NULL,NULL,NULL,NULL,NULL,NULL,'USD','USD per YES contract',b.yes_bid,b.yes_ask,b.last_trade,b.revision,NULL,NULL,NULL
FROM (
    SELECT DISTINCT ON (instrument_id,((period_end AT TIME ZONE 'America/New_York')-interval '1 microsecond')::date)
      * FROM paper_market.latest_daily_bars
    ORDER BY instrument_id,((period_end AT TIME ZONE 'America/New_York')-interval '1 microsecond')::date,
      period_end DESC,revision DESC
) b
UNION ALL
SELECT instrument_id,session,'KALSHI',CASE WHEN eod_mark IS NOT NULL THEN 'PERP_MIDNIGHT_SETTLEMENT' END,
    NULL,NULL,NULL,eod_mark,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'USD','USD per contract',NULL,NULL,NULL,NULL,
    mark,observed_at,mark_basis
FROM (
 SELECT DISTINCT ON (instrument_id,session) instrument_id,session,mark,observed_at,mark_basis,
    max(mark) FILTER(WHERE midnight_settlement) OVER (PARTITION BY instrument_id,session) AS eod_mark
 FROM (
    SELECT p.*, ((observed_at AT TIME ZONE 'America/New_York')-interval '1 microsecond')::date AS session,
      mark_basis='Kalshi settlement mark' AND (observed_at AT TIME ZONE 'America/New_York')::time=time '00:00'
        AS midnight_settlement
    FROM paper_ref.perp_observation p WHERE observed_at<=now()
 ) x ORDER BY instrument_id,session,observed_at DESC
) k;

CREATE TABLE IF NOT EXISTS paper_ref.corporate_action (
    action_id text PRIMARY KEY,instrument_id bigint NOT NULL REFERENCES paper_ref.instrument,kind text NOT NULL,
    ex_date date NOT NULL,pay_date date,record_date date,declaration_date date,dividend numeric,
    numerator numeric,denominator numeric,frequency text,provider text NOT NULL
);
CREATE INDEX IF NOT EXISTS reference_action_by_date ON paper_ref.corporate_action(ex_date,instrument_id);
CREATE TABLE IF NOT EXISTS paper_ref.action_coverage (
    instrument_id bigint REFERENCES paper_ref.instrument,start_date date,through_date date,
    provider text NOT NULL,fetched_at timestamptz NOT NULL,PRIMARY KEY(instrument_id,start_date,through_date,provider)
);
CREATE OR REPLACE VIEW paper_ref.action_entitlement AS
SELECT a.vendor_event_id AS action_id,b.portfolio_id,p.name AS portfolio,b.account_id,z.name AS account,
 b.sleeve_id,s.name AS sleeve, max(a.quantity_before) FILTER(WHERE a.phase IN ('EX','SPLIT')) AS entitled_quantity,
 sum(a.amount) FILTER(WHERE a.phase='EX') AS accrued,sum(a.amount) FILTER(WHERE a.phase='PAY') AS paid,
 min(b.event_date) FILTER(WHERE a.phase='EX') AS accrued_on,min(b.event_date) FILTER(WHERE a.phase='PAY') AS paid_on
FROM paper_book.listed_action a JOIN paper_book.booking b USING(booking_id)
JOIN paper_book.portfolio p USING(portfolio_id) JOIN paper_book.account z ON z.account_id=b.account_id
JOIN paper_book.sleeve s ON s.sleeve_id=b.sleeve_id
GROUP BY a.vendor_event_id,b.portfolio_id,p.name,b.account_id,z.name,b.sleeve_id,s.name;
GRANT USAGE ON SCHEMA paper_ref TO saix_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA paper_ref TO saix_reader;
