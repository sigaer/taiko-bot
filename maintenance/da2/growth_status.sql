-- psql -v run=... -v week=... -v ON_ERROR_STOP=1 -f growth_status.sql
BEGIN READ ONLY;
SET LOCAL lock_timeout = '1s';
SET LOCAL statement_timeout = '10s';
SELECT r.schema_version,p.status
FROM growth.migration_run r JOIN growth.partition p USING(run_id)
WHERE r.run_id=:'run'::uuid AND p.partition_key='runtime';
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
