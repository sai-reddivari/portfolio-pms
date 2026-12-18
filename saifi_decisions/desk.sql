CREATE OR REPLACE FUNCTION saifi_control.check_desk() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE t desk.ticket%ROWTYPE;
BEGIN
 SELECT * INTO STRICT t FROM desk.ticket WHERE id=NEW.ticket FOR UPDATE;
 PERFORM saifi_control.check_order(NEW.qty,NEW.px,(SELECT sum(leaves) FROM desk.working WHERE ticket=t.id),t.limit_px,t.side);
 INSERT INTO saifi_control.journal(ref,kind,purpose,evidence)
 VALUES ('fill/'||NEW.id,'desk fill','Investor order',jsonb_build_object('order',to_jsonb(t),'event',to_jsonb(NEW)));
 RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER validate_fill BEFORE INSERT ON desk.event FOR EACH ROW WHEN (NEW.kind='fill') EXECUTE FUNCTION saifi_control.check_desk();
CREATE OR REPLACE FUNCTION saifi_control.record_posting() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 INSERT INTO saifi_control.journal(ref,kind,purpose,evidence,booking_id)
 VALUES ('trade/'||NEW.booking_id,'allocation','Investor order',to_jsonb(NEW),NEW.booking_id);
 RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER record_posting AFTER INSERT ON desk.posting FOR EACH ROW EXECUTE FUNCTION saifi_control.record_posting();
