-- Optional manual review. Supply :run and a Shanghai Monday epoch :week.
-- A cell for an incomplete return week is NULL, never zero.
BEGIN READ ONLY;
SET LOCAL lock_timeout = '1s';
SET LOCAL statement_timeout = '10s';
WITH parameter AS (
    SELECT :'run'::uuid AS batch, :'week'::bigint AS monday,
           to_timestamp(:'week'::bigint) AT TIME ZONE 'Asia/Shanghai' AS local_time,
           floor(extract(epoch FROM transaction_timestamp()))::bigint AS as_of
), windows AS (
    SELECT batch, n, monday + n * 604800 AS first, monday + (n+1) * 604800 AS last
    FROM parameter CROSS JOIN (VALUES (0), (1), (4)) t(n)
    WHERE extract(isodow FROM local_time)=1 AND local_time::time = time '00:00'
      AND monday + (n+1) * 604800 <= as_of
), observations AS (
    SELECT 'delivered' AS metric, v.player, w.n
    FROM growth.makina_visit v JOIN windows w ON v.run_id=w.batch
      AND v.delivered_at >= w.first AND v.delivered_at < w.last
    WHERE v.kind='visit' AND v.request_key<>''
    UNION ALL
    SELECT 'practiced' AS metric, e.player, w.n
    FROM growth.practice_event e JOIN windows w ON e.run_id=w.batch AND e.reward_week=w.first
    WHERE e.kind='play' AND NOT EXISTS (
        SELECT 1 FROM growth.practice_event amended
        WHERE amended.run_id=e.run_id AND amended.player=e.player AND amended.chart=e.chart
          AND amended.id>e.id AND amended.event_key='revision/' || e.id
    )
), cohort AS (
    SELECT metric, player, bool_or(n=1) AS next_week, bool_or(n=4) AS fourth_week
    FROM observations GROUP BY metric,player HAVING bool_or(n=0)
)
SELECT metric, count(*) AS initial_accounts,
       CASE WHEN EXISTS (SELECT FROM windows WHERE n=1) THEN count(*) FILTER (WHERE next_week) END AS returned_w1,
       CASE WHEN EXISTS (SELECT FROM windows WHERE n=4) THEN count(*) FILTER (WHERE fourth_week) END AS returned_w4
FROM cohort GROUP BY metric ORDER BY metric;
COMMIT;
