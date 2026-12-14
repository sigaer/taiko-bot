#!/bin/bash
# Local physical recovery exercise, never accepts a running server as a source.
set -euo pipefail
umask 077
test "$(id -u)" != 0
bin=${DA2_PG_BIN:?Set DA2_PG_BIN}
work=$(mktemp -d /var/tmp/da2-recovery.XXXXXXXX)
cd "$work"
mkdir primary_socket restore_socket wal
unset PGHOST PGHOSTADDR PGPORT PGDATABASE PGUSER PGOPTIONS PGPASSWORD PGSERVICE PGSERVICEFILE PGPASSFILE
export PGHOST="$work/primary_socket" PGDATABASE=postgres PGPORT=54927 PGCONNECT_TIMEOUT=3
cleanup() {
  for node in restored primary;do
    if test -f "$node/postmaster.pid";then "$bin/pg_ctl" -D "$node" -m fast -w stop >/dev/null; fi
  done
}
trap cleanup EXIT
"$bin/initdb" -D primary --auth-local=peer --auth-host=reject --no-locale -E UTF8 >init.log
cat >> primary/postgresql.conf <<EOF
listen_addresses = ''
port = 54927
unix_socket_directories = '$work/primary_socket'
wal_level = replica
archive_mode = on
archive_command = 'test ! -e "$work/wal/%f" && cp "%p" "$work/wal/%f.tmp" && mv "$work/wal/%f.tmp" "$work/wal/%f" || cmp -s "%p" "$work/wal/%f"'
EOF
"$bin/pg_ctl" -D primary -l "$work/primary.log" -w start >/dev/null
sql() { "$bin/psql" -X -v ON_ERROR_STOP=1 -Atq "$@"; }
sql -c "CREATE TABLE watermarks(seq bigint PRIMARY KEY, observation text); INSERT INTO watermarks VALUES (1,'base')"
"$bin/pg_basebackup" -D baseline -X stream --checkpoint=fast --manifest-checksums=SHA256
"$bin/pg_verifybackup" baseline
sql -c "INSERT INTO watermarks VALUES (2,'before')"
point=$(sql -c "SELECT pg_create_restore_point('da2_fence')")
sql -c "INSERT INTO watermarks VALUES (3,'after')"
wal=$(sql -c 'SELECT pg_walfile_name(pg_current_wal_insert_lsn())')
sql -c 'SELECT pg_switch_wal()' >/dev/null
for i in {1..60}; do test -f "wal/$wal" && break; sleep 1; done
test -s "wal/$wal"
test "$(sql -c 'SELECT failed_count FROM pg_stat_archiver')" = 0
test "$(sql -c 'SELECT count(*) FROM watermarks')" = 3
"$bin/pg_ctl" -D primary -m fast -w stop >/dev/null
start=$SECONDS
cp -a baseline restored
cat >> restored/postgresql.conf <<EOF
unix_socket_directories = '$work/restore_socket'
port = 54928
archive_mode = off
restore_command = 'cp "$work/wal/%f" "%p"'
recovery_target_name = 'da2_fence'
recovery_target_action = 'promote'
EOF
touch restored/recovery.signal
export PGHOST="$work/restore_socket" PGPORT=54928
"$bin/pg_ctl" -D restored -l "$work/recovery.log" -w start >/dev/null
for i in {1..60};do test "$(sql -c 'SELECT pg_is_in_recovery()')" = f && break; sleep 1;done
test "$(sql -c "SELECT NOT pg_is_in_recovery() AND pg_last_wal_replay_lsn() >= '$point'::pg_lsn")" = t
test "$(sql -c "SELECT string_agg(observation,',' ORDER BY seq) FROM watermarks")" = base,before
printf 'verified PITR fence=%s elapsed_seconds=%d origin_rows=3 recovered_rows=2 archiver_errors=0 same_host=true\n' "$point" "$((SECONDS-start))"
