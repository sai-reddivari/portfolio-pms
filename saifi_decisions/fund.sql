CREATE OR REPLACE FUNCTION saifi_control.overlay() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE b paper_book.booking%ROWTYPE; proposal jsonb;
BEGIN
 SELECT * INTO STRICT b FROM paper_book.booking WHERE booking_id=NEW.booking_id;
 IF b.source<>'OVERLAY_BETA_V1' THEN RETURN NEW; END IF;
 IF NEW.action<>'BUY' OR NEW.price>=1 OR NEW.fee<0 THEN RAISE EXCEPTION 'Invalid protection fill'; END IF;
 IF b.external_id LIKE 'review/%' THEN
  SELECT evidence INTO STRICT proposal FROM saifi_control.journal WHERE ref=b.external_id AND kind='approved' AND purpose='Protection';
  IF (proposal->>'ticker'=NEW.ticker AND proposal->>'outcome'=NEW.outcome AND
      (proposal->>'quantity')::numeric=NEW.quantity AND
      (proposal->>'cost')::numeric>=NEW.quantity*NEW.price+NEW.fee AND
      (proposal->>'expires')::timestamptz>=clock_timestamp() AND
      (proposal->>'sleeve')=(SELECT strategy FROM paper_book.strategy_directory WHERE sleeve_id=b.sleeve_id AND sub_strategy='Hedge'))
      IS NOT TRUE THEN RAISE EXCEPTION 'Approval expired or differs from fill'; END IF;
 ELSE
  IF NEW.quantity*NEW.price+NEW.fee>50 THEN RAISE EXCEPTION 'Legacy trial cap'; END IF;
  proposal=jsonb_build_object('quantity',NEW.quantity,'price',NEW.price);
 END IF;
 PERFORM saifi_control.check_order(NEW.quantity,NEW.price,(proposal->>'quantity')::numeric,(proposal->>'price')::numeric,1);
 INSERT INTO saifi_control.journal(ref,kind,purpose,evidence,booking_id)
 VALUES ('posted/'||b.external_id,'paper fill','Protection',jsonb_build_object('order',b.external_id,'fill',to_jsonb(NEW)),NEW.booking_id);
 RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER validate_overlay AFTER INSERT ON paper_book.binary_fill FOR EACH ROW EXECUTE FUNCTION saifi_control.overlay();
