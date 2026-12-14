#!/bin/bash
# Disposable local cluster only. Peer bootstrap and SCRAM service logins, no TCP.
set -eu
umask 077
bin=${DA2_PG_BIN:?}
test "$(id -u)" = 0
root=$(pwd)
unset PGHOST PGHOSTADDR PGPORT PGDATABASE PGUSER PGOPTIONS PGPASSWORD PGSERVICE PGSERVICEFILE PGPASSFILE
DA2_TEST_SOCKET=$(mktemp -d /var/tmp/da2-access.XXXXXXXX)
export DA2_TEST_SOCKET
export DA2_TEST_DB=da2_roles_test DA2_TEST_PORT=54932 TAIKO_ALLOW_TEST_DB_MUTATION=1
CREDENTIALS_DIRECTORY=$(mktemp -d /var/tmp/da2-testkeys.XXXXXXXX)
export CREDENTIALS_DIRECTORY
cd "$DA2_TEST_SOCKET"
chown nobody:nogroup .
pg() { local program=$1; shift; runuser -u nobody -- "$bin/$program" "$@"; }
pg initdb -D db -U da2_admin --auth-local=peer --auth-host=reject --no-locale -E UTF8 >init.log
printf 'local all da2_admin peer map=qa\nlocal all all scram-sha-256\n' >db/pg_hba.conf
printf 'qa root da2_admin\n' >db/pg_ident.conf
printf "listen_addresses=''\nport=54932\nunix_socket_directories='%s'\n" "$PWD" >>db/postgresql.conf
pg pg_ctl -D db -l lab.log -w start >/dev/null
trap 'cd "$DA2_TEST_SOCKET"; pg pg_ctl -D db -w -m fast stop >/dev/null' EXIT
"$bin/createdb" -U da2_admin -h "$PWD" -p 54932 "$DA2_TEST_DB"
cd "$root"
python3 -B -m da2.ops.rehearse
