-- Aggregate metrics only. Never export statement text, application payloads or connection strings.
SELECT current_database() AS db,
 (SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend') AS clients,
 current_setting('max_connections')::integer AS capacity,
 (SELECT count(*) FROM pg_stat_activity WHERE wait_event_type='Lock') AS blocked,
 (SELECT count(*) FROM pg_stat_activity WHERE xact_start < now()-interval '30 seconds') AS long_tx,
 d.deadlocks,d.temp_bytes,a.failed_count AS wal_failures,a.last_archived_time,
 current_setting('archive_mode') AS archiving,
 (SELECT count(*) FROM pg_stat_replication WHERE state='streaming') AS streaming,
 (SELECT max(pg_wal_lsn_diff(pg_current_wal_lsn(),replay_lsn)) FROM pg_stat_replication) AS replay_bytes,
 (SELECT max(pg_wal_lsn_diff(pg_current_wal_lsn(),restart_lsn)) FROM pg_replication_slots) AS retained_bytes
FROM pg_stat_database d CROSS JOIN pg_stat_archiver a WHERE d.datname=current_database();
