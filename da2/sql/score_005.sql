-- Store the common chart attributes once per chart rather than a row per scalar.
ALTER TABLE score.chart_score
    ADD COLUMN highscore_datetime text,
    ADD COLUMN update_datetime text,
    ADD COLUMN highscore_mode bigint,
    ADD COLUMN hiroba_crown text,
    ADD COLUMN hiroba_badge text,
    ADD COLUMN option_0 text,
    ADD COLUMN option_1 text,
    ADD COLUMN option_2 text,
    ADD COLUMN option_3 text;
CREATE OR REPLACE VIEW score.visible_chart AS SELECT c.* FROM score.chart_score c
WHERE EXISTS (SELECT FROM score.visible_document v WHERE
(v.run_id,v.partition_key,v.source_id,v.digest)=(c.run_id,c.partition_key,c.source_id,c.digest));
