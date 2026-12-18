-- Authoritative current is selected only from a verified managed head.
CREATE VIEW score.visible_document AS
SELECT o.run_id,o.partition_key,o.source_id,o.revision,o.logical_name,o.ordinal,o.digest,o.mtime_ns
FROM score.observation o JOIN score.head h
 ON (h.run_id,h.partition_key,h.source_id,h.commit_id)=(o.run_id,o.partition_key,o.source_id,o.revision)
JOIN score.partition p ON (p.run_id,p.partition_key)=(o.run_id,o.partition_key)
WHERE p.status='verified' AND h.sequence>=0 AND o.source_id IS NOT NULL;
CREATE VIEW score.visible_chart AS SELECT c.* FROM score.chart_score c
WHERE EXISTS (SELECT FROM score.visible_document v WHERE
(v.run_id,v.partition_key,v.source_id,v.digest)=(c.run_id,c.partition_key,c.source_id,c.digest));
CREATE VIEW score.visible_field AS SELECT f.* FROM score.field_value f
WHERE EXISTS (SELECT FROM score.visible_document v WHERE
(v.run_id,v.partition_key,v.source_id,v.digest)=(f.run_id,f.partition_key,f.source_id,f.digest));
GRANT SELECT ON score.visible_document,score.visible_chart,score.visible_field TO da2_score_app;
