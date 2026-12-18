CREATE SCHEMA IF NOT EXISTS saifi_control;
CREATE TABLE IF NOT EXISTS saifi_control.journal(
  ref text PRIMARY KEY, recorded timestamptz NOT NULL DEFAULT clock_timestamp(),
  kind text NOT NULL, purpose text NOT NULL, evidence jsonb NOT NULL,
  booking_id bigint UNIQUE REFERENCES paper_book.booking(booking_id));
ALTER TABLE saifi_control.journal ADD COLUMN IF NOT EXISTS author_xid xid8;
ALTER TABLE saifi_control.journal ALTER COLUMN author_xid SET DEFAULT pg_current_xact_id();
CREATE OR REPLACE FUNCTION saifi_control.immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Decision history is append only'; END $$;
CREATE OR REPLACE TRIGGER immutable BEFORE UPDATE OR DELETE ON saifi_control.journal
FOR EACH ROW EXECUTE FUNCTION saifi_control.immutable();
CREATE OR REPLACE FUNCTION saifi_control.check_order(q numeric,px numeric,available numeric,price_limit numeric,direction int)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 IF (q>0 AND q=trunc(q) AND q<=available AND px>0 AND direction IN (-1,1)
     AND direction*(px-price_limit)<=0 AND px<'Infinity'::numeric AND available<'Infinity'::numeric
     AND price_limit>0 AND price_limit<'Infinity'::numeric) IS NOT TRUE
 THEN RAISE EXCEPTION 'Invalid paper size, leaves or price limit'; END IF;
END $$;
