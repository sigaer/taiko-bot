-- Transport retries must retain the original acknowledgement timestamp. A
-- separate later send of the same sheet has its own receipt and delivery id.
CREATE OR REPLACE FUNCTION portfolio.check_acknowledgement() RETURNS trigger
 LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
DECLARE prior record;
BEGIN
 PERFORM pg_advisory_xact_lock(hashtextextended(NEW.run_id::text||'/portfolio/'||NEW.scope_key,0));
 SELECT actions,growth INTO prior FROM portfolio.live_bot_sheet_delivery
 WHERE run_id=NEW.run_id AND scope_key=NEW.scope_key AND batch=NEW.batch AND at=NEW.at
 ORDER BY id LIMIT 1;
 IF FOUND THEN
    IF prior.actions IS DISTINCT FROM NEW.actions OR prior.growth IS DISTINCT FROM NEW.growth THEN
      RAISE EXCEPTION 'delivery acknowledgement changed' USING ERRCODE='23505';
    END IF;
    RETURN NULL;
 END IF;
 RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER check_acknowledgement BEFORE INSERT ON portfolio.live_bot_sheet_delivery
 FOR EACH ROW EXECUTE FUNCTION portfolio.check_acknowledgement();
