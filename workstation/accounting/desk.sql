-- Only installed in the separate local paper desk database.
CREATE SCHEMA IF NOT EXISTS desk;
CREATE TABLE IF NOT EXISTS desk.price (
  instrument_id bigint REFERENCES paper_book.listed_instrument,
  session date NOT NULL, mark numeric NOT NULL CHECK(mark>0),
  source text NOT NULL, PRIMARY KEY(instrument_id,session)
);
CREATE TABLE IF NOT EXISTS desk.template (
  model text, session date, sleeve text, instrument_id bigint, value numeric NOT NULL CHECK(value>0),
  PRIMARY KEY(model,session,sleeve,instrument_id),
  FOREIGN KEY(instrument_id,session) REFERENCES desk.price
);
CREATE TABLE IF NOT EXISTS desk.fund (
  portfolio_id bigint PRIMARY KEY REFERENCES paper_book.portfolio,
  mandate text NOT NULL, inception date NOT NULL, origin text NOT NULL
);
CREATE TABLE IF NOT EXISTS desk.destination (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  portfolio_id bigint NOT NULL REFERENCES desk.fund,
  account_id bigint NOT NULL, sleeve_id bigint NOT NULL,
  FOREIGN KEY(portfolio_id,account_id) REFERENCES paper_book.account(portfolio_id,account_id),
  FOREIGN KEY(portfolio_id,sleeve_id) REFERENCES paper_book.sleeve(portfolio_id,sleeve_id),
  UNIQUE(account_id,sleeve_id)
);
CREATE TABLE IF NOT EXISTS desk.idea (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  destination bigint NOT NULL REFERENCES desk.destination, thesis text NOT NULL,
  objective text NOT NULL, parent_id bigint REFERENCES desk.idea,
  target_pct numeric CHECK(target_pct>0 AND target_pct<=100),
  origin text NOT NULL, researcher text, decided_by text NOT NULL,
  created_at timestamptz DEFAULT now()
);
CREATE TABLE IF NOT EXISTS desk.ticket (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  symbol text NOT NULL REFERENCES paper_book.listed_instrument(symbol),
  side int NOT NULL CHECK(side IN (1,-1)), limit_px numeric NOT NULL CHECK(limit_px>0),
  session date NOT NULL, source text NOT NULL, idea_id bigint REFERENCES desk.idea,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS desk.allocation (
  ticket bigint REFERENCES desk.ticket, destination bigint REFERENCES desk.destination,
  shares int NOT NULL CHECK(shares>0), PRIMARY KEY(ticket,destination)
);
CREATE TABLE IF NOT EXISTS desk.event (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  ticket bigint NOT NULL REFERENCES desk.ticket, kind text NOT NULL CHECK(kind IN ('fill','cancel','ack')),
  session date NOT NULL, qty int, px numeric,
  CHECK((kind='fill' AND qty IS NOT NULL AND qty>0 AND px IS NOT NULL AND px>0)
       OR (kind<>'fill' AND qty IS NULL AND px IS NULL)),
  recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE(ticket,id,session)
);
CREATE TABLE IF NOT EXISTS desk.trade (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  ticket bigint, destination bigint, session date NOT NULL,
  FOREIGN KEY(ticket,destination) REFERENCES desk.allocation,
  UNIQUE(ticket,destination,session), UNIQUE(ticket,id,session)
);
CREATE TABLE IF NOT EXISTS desk.posting (
  booking_id bigint PRIMARY KEY REFERENCES paper_book.listed_fill,
  ticket bigint NOT NULL, execution bigint NOT NULL, trade_id bigint NOT NULL, session date NOT NULL,
  FOREIGN KEY(ticket,execution,session) REFERENCES desk.event(ticket,id,session),
  FOREIGN KEY(ticket,trade_id,session) REFERENCES desk.trade(ticket,id,session),
  UNIQUE(execution,trade_id)
);
CREATE TABLE IF NOT EXISTS desk.receipt (
  request_id text PRIMARY KEY, body jsonb NOT NULL, result jsonb NOT NULL
);
CREATE OR REPLACE VIEW desk.trade_history AS
 SELECT t.id trade_id,t.ticket order_id,t.destination,t.session,tkt.symbol,tkt.idea_id,
        tkt.source,sum(f.quantity)::bigint qty,sum(f.quantity*f.price) principal,
        sum(f.price*f.quantity)/sum(f.quantity) average,count(*) fills,min(p.booking_id) first_booking
 FROM desk.trade t JOIN desk.ticket tkt ON tkt.id=t.ticket
 JOIN desk.posting p ON p.trade_id=t.id JOIN paper_book.listed_fill f USING(booking_id)
 GROUP BY t.id,tkt.id;
CREATE OR REPLACE VIEW desk.routing AS
 SELECT x.id,d.*,a.account_id,a.name account FROM desk.destination x
 JOIN paper_book.strategy_directory d USING(portfolio_id,sleeve_id)
 JOIN paper_book.account a USING(portfolio_id,account_id);
CREATE OR REPLACE VIEW desk.working AS
 WITH filled AS (SELECT order_id,destination,sum(abs(qty))::bigint qty FROM desk.trade_history GROUP BY 1,2)
 SELECT a.*,o.side,o.symbol,o.limit_px,coalesce(f.qty,0) filled,
        CASE WHEN EXISTS(SELECT FROM desk.event WHERE ticket=a.ticket AND kind='ack')
          THEN 0 ELSE a.shares-coalesce(f.qty,0) END AS leaves
 FROM desk.allocation a JOIN desk.ticket o ON o.id=a.ticket
 LEFT JOIN filled f ON f.order_id=a.ticket AND f.destination=a.destination;
DO $$
DECLARE tab text;
BEGIN
 FOR tab IN SELECT unnest(ARRAY['ticket','allocation','event','trade','posting','receipt','idea','fund','destination']) LOOP
  EXECUTE format('CREATE OR REPLACE TRIGGER immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON desk.%I
     FOR EACH STATEMENT EXECUTE FUNCTION paper_book.reject_ledger_edit()',tab);
 END LOOP;
END $$;
