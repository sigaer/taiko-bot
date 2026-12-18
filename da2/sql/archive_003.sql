-- Historical facts survive a missing account. This view grants no application authority.
CREATE VIEW archive.annual_unresolved WITH (security_invoker=true) AS
 SELECT b.run_id,'participant'::text AS kind,b.ordinal,b.id AS participant,b.user_id
 FROM archive.web_beta_participants b
 WHERE b.user_id IS NOT NULL AND NOT EXISTS(
  SELECT FROM archive.web_user_accounts a WHERE a.run_id=b.run_id AND a.id=b.user_id)
 UNION ALL
 SELECT e.run_id,'event',e.ordinal,e.participant_id,e.user_id
 FROM archive.web_beta_events e
 WHERE e.user_id IS NOT NULL AND NOT EXISTS(
  SELECT FROM archive.web_user_accounts a WHERE a.run_id=e.run_id AND a.id=e.user_id);
GRANT SELECT ON archive.annual_unresolved TO da2_archive_loader;
