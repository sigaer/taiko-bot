"""PostgreSQL implementation of the Sakura command routing 0.1.4 storage interface."""
from contextlib import ExitStack
from functools import lru_cache
import json
from uuid import uuid4

from .control_switch import active, claim, flags, hashed
from .db import transaction
from .runtime import dedicated, run_id


def manifest_hash(rows, exclusions):
    return hashed(json.dumps([rows, exclusions], sort_keys=True, ensure_ascii=False, allow_nan=False))


def publish(cur, role, rows, exclusions):
    version = manifest_hash(rows, exclusions)
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                (f"route/{run_id()}/{role}",))
    cur.execute("""SELECT digest FROM control.route_manifest WHERE run_id=%s AND role=%s
                   ORDER BY version DESC LIMIT 1""", (run_id(), role))
    if cur.fetchone() != (version,):
        cur.execute("""INSERT INTO control.route_manifest(run_id,role,rules,exclusions,digest)
                       VALUES (%s,%s,%s,%s,%s)""",
                    (run_id(), role, json.dumps(rows, ensure_ascii=False), exclusions, version))


@lru_cache(maxsize=4)
def _index(run, revision):
    from sakura_command_routing.songs import read_index
    from . import catalog

    titles, partial = read_index('taiko', 'songs', json.dumps(catalog.songs()))
    try:
        aliases = catalog.read('song_alias.json')
    except KeyError:
        return titles, partial
    exact, _ = read_index('taiko', 'aliases', json.dumps(aliases))
    return titles | exact, partial


class RoutingStore:
    def __init__(self, _directory):
        self.worker = str(uuid4())
        self.leases = {}

    def publish(self, role, rows, excluded_groups=(), song_sources=None):
        # The external package can supply path hints. Public song data is read
        # only from this run's catalog. Paths never enter the live manifest.
        with active() as cur:
            publish(cur, role, rows, sorted(hashed(str(group)) for group in excluded_groups))

    def _manifests(self):
        with active(readonly=True) as cur:
            cur.execute("""SELECT DISTINCT ON(role) role,rules,exclusions,digest FROM control.route_manifest
                           WHERE run_id=%s ORDER BY role,version DESC""", (run_id(),))
            result = {}
            for role, rows, excluded, checksum in cur:
                if manifest_hash(rows, excluded) != checksum:
                    raise ValueError('routing configuration checksum mismatch')
                result[role] = dict(rows=rows, excluded_groups=excluded)
            return result

    def manifest(self, role):
        return self._manifests().get(role, dict(rows=[], excluded_groups=[]))

    def rows(self):
        return [row for record in self._manifests().values() for row in record['rows']]

    def feature_flags(self, group):
        return flags(group)

    def song_matches(self, needle, roles):
        from . import catalog
        result = dict.fromkeys(roles, 0)
        if 'taiko' in result:
            exact, titles = _index(run_id(), catalog.revision())
            result['taiko'] = 2 if needle in exact else int(any(needle in title for title in titles))
        return result

    def recent_role(self, key):
        with active(readonly=True) as cur:
            cur.execute("""SELECT role FROM control.recent_game WHERE run_id=%s AND key_hash=%s
                           AND updated > extract(epoch FROM clock_timestamp()) - 1800""",
                        (run_id(), hashed(key)))
            row = cur.fetchone()
            return row[0] if row else None

    def remember_role(self, key, role):
        with active() as cur:
            cur.execute("""INSERT INTO control.recent_game VALUES(%s,%s,%s,extract(epoch FROM clock_timestamp()))
                           ON CONFLICT(run_id,key_hash) DO UPDATE SET role=excluded.role,updated=excluded.updated""",
                        (run_id(), hashed(key), role))

    def membership(self, scope, role, connected=True):
        # One session advisory lock per connected adapter. PostgreSQL releases
        # it automatically on process loss; stale membership rows are ignored.
        key = (run_id(), hashed(scope), role, self.worker)
        if not connected:
            lease = self.leases.pop(key, None)
            if lease:
                lease.close()
            with active() as cur:
                cur.execute("""DELETE FROM control.route_member
                               WHERE (run_id,scope_hash,role,worker)=(%s,%s,%s,%s)""", key)
            return
        if key in self.leases:
            with active(readonly=True) as cur:
                if self._connected(cur, key):
                    return
            self.leases.pop(key).close()
        with ExitStack() as stack:
            conn = stack.enter_context(dedicated("control"))
            with transaction(conn, 'control') as cur:
                cur.execute("SELECT set_config('taiko.run_id',%s,true)", (run_id(),))
                cur.execute("SELECT pg_advisory_lock(hashtextextended(%s,17))", ('/'.join(key),))
                cur.execute('INSERT INTO control.route_member VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING', key)
            self.leases[key] = stack.pop_all()

    @staticmethod
    def _connected(cur, key):
        # Shared probes never make other readers mistake a dead peer for a
        # live member. Only the session's exclusive lock proves membership.
        cur.execute("SELECT pg_try_advisory_xact_lock_shared(hashtextextended(%s,17))", ('/'.join(key),))
        return not cur.fetchone()[0]

    def available(self, scope, local_role, groups=()):
        scope_hash = hashed(scope)
        with active() as cur:
            cur.execute("""SELECT role,worker::text FROM control.route_member
                           WHERE run_id=%s AND scope_hash=%s""", (run_id(), scope_hash))
            roles = {local_role}
            for role, worker in cur.fetchall():
                key = (run_id(), scope_hash, role, worker)
                if self._connected(cur, key):
                    roles.add(role)
        manifests = self._manifests()
        excluded = {hashed(str(group)) for group in groups if group}
        return {role for role in roles if not excluded.intersection(manifests.get(role, {}).get('excluded_groups', ()))}

    def claim(self, key):
        return claim('routing', key)


def install(role):
    # The pinned package has no store parameter. Its installer captures one
    # instance in startup and dispatch callbacks. Restore the class on exit.
    from sakura_command_routing import runtime
    if getattr(runtime, '_installed', None) is not None:
        if getattr(runtime, '_taiko_pg_run', None) != run_id():
            raise RuntimeError('routing backend already initialized in a different runtime')
    original = runtime.RoutingStore
    try:
        runtime.RoutingStore = RoutingStore
        result = runtime.install(role)
        runtime._taiko_pg_run = run_id()
        return result
    finally:
        runtime.RoutingStore = original
