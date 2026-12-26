-- psql -v run=... -v week=... -v ON_ERROR_STOP=1 -f growth_status.sql
\set ON_ERROR_STOP on
BEGIN READ ONLY;
SET LOCAL lock_timeout = '1s';
SET LOCAL statement_timeout = '10s';
-- Require exactly one runtime and a Shanghai Monday at midnight, in seconds.
-- With no row, psql stops at gset before printing any misleading zero totals.
WITH input AS (
  SELECT to_timestamp(:'week'::bigint) AT TIME ZONE 'Asia/Shanghai' AS local_time
)
SELECT r.schema_version,p.status,to_char(local_time, 'YYYY-MM-DD') AS monday
FROM growth.migration_run r JOIN growth.partition p USING(run_id) CROSS JOIN input
WHERE r.run_id=:'run'::uuid AND p.partition_key='runtime'
  AND :'week' ~ '^[0-9]{1,10}$' AND local_time=date_trunc('week', local_time)
\gset checked_
SELECT :'checked_schema_version'::integer AS schema_version, :'checked_status' AS status;
SELECT :'checked_monday' AS shanghai_monday;
SELECT state,count(*) FROM growth.makina_send_intent
WHERE run_id=:'run'::uuid GROUP BY state;
SELECT count(*) AS retry_queues, min(updated_at) AS oldest_queue_update
FROM growth.makina_setting WHERE run_id=:'run'::uuid AND name LIKE 'visit.retry.%';
SELECT count(*) AS pending_goal_gaps
FROM growth.practice_evidence_gap WHERE run_id=:'run'::uuid;
SELECT count(*) AS over_budget FROM (
  SELECT player FROM growth.weekly_reward_opportunity
  WHERE run_id=:'run'::uuid AND week=:'week'::bigint
  GROUP BY player HAVING count(slot)>12 OR count(slot)<>count(DISTINCT slot)
    OR count(*)<>count(DISTINCT chart) OR sum(growth)>100
) q;
SELECT count(*) AS over_rewards FROM (
  SELECT player FROM growth.reward WHERE run_id=:'run'::uuid AND week=:'week'::bigint
  GROUP BY player HAVING sum(bond)>4
    OR sum(exp) FILTER (WHERE kind='WeeklyExtra')>35
    OR sum(sand) FILTER (WHERE kind='WeeklyExtra')>35
    OR sum(exp) FILTER (WHERE kind='GoalReward')>100
    OR sum(sand) FILTER (WHERE kind='GoalReward')>100
    OR sum(exp) FILTER (WHERE kind NOT IN ('WeeklyExtra','GoalReward'))>100
    OR sum(sand) FILTER (WHERE kind NOT IN ('WeeklyExtra','GoalReward'))>80
) q;
COMMIT;
