"""Exact PG16 runtime, loader and service permissions for the growth upgrade."""
from .access import BUDGET

BASE_PINS = frozenset("""
    achievement_unlock activity continuous_adoption continuous_target_action crown_milestone cycle
    display_receipt equipped_title evidence_event growth_memory inventory_entitlement ledger_source
    legacy_milestone legacy_profile migration_run mission mission_replacement_history partition
    plan_generation player practice_delivery_sync practice_event practice_evidence_gap practice_first_grant
    practice_observation practice_pending_goal practice_preferences practice_sync_cursor practice_target
    practice_target_exposure profile purchase purchase_quote reward rule_config weekly_reward_budget
    weekly_reward_opportunity
""".split())
RUNTIME = "(run_id = (current_setting('taiko.run_id'::text))::uuid)"
PIN = "(run_id = ( SELECT da2_endpoint.authorized_run() AS authorized_run))"

OWNER, APP, LOADER = ("da2_growth_" + role for role in ("owner", "app", "loader"))
# Canonical pg_proc.prosrc from maintenance/da2/production/run_scope.sql.
SCOPE = "6fa067f791f3b21ebc720a284307f00574b4a4ca8fb6035c6fd57430a6d5f606"
UNSCOPED = {"schema_history", "ledger_row", "difference", "inbox", "outbox"}
CONTROL = {"migration_run", "partition"}
ADDITIONS = {
    6: {"makina_goal_hint", "makina_visit", "makina_visit_event"},
    7: {"makina_setting", "equipped_item", "personal_memory", "practice_checklist", "makina_review"},
    8: {"makina_send_intent"},
    9: {"makina_progress"},
}
SEQUENCES = {name + "_id_seq" for name in (
    "activity", "continuous_target_action", "evidence_event", "mission", "plan_generation",
    "practice_event", "practice_target", "purchase", "reward")}
READ = {"schema_history", "rule_config"} | CONTROL
APPEND = {"crown_milestone", "display_receipt", "evidence_event", "inbox", "ledger_source",
          "outbox", "reward", "makina_visit", "makina_visit_event"}


def _roles(cur):
    growth = [OWNER, APP, LOADER]
    cur.execute("""SELECT rolname FROM pg_roles WHERE rolname=ANY(%s)
                AND NOT (rolinherit OR rolcanlogin OR rolsuper OR rolcreaterole OR rolcreatedb
                         OR rolbypassrls OR rolreplication)""", (growth,))
    if len(cur.fetchall()) != len(growth):
        raise ValueError("unexpected growth role attributes")
    expected = {"taiko_" + name: (limit, "growth" in domains) for name, (limit, domains) in BUDGET.items()}
    cur.execute("""SELECT rolname,rolconnlimit,pg_has_role(rolname,'da2_growth_app','SET')
                   FROM pg_roles WHERE rolname=ANY(%s) AND rolcanlogin
                     AND has_database_privilege(rolname,current_database(),'CONNECT')
                     AND NOT (rolinherit OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolsuper
                              OR rolreplication OR pg_has_role(rolname,'da2_growth_owner','SET')
                              OR pg_has_role(rolname,'da2_growth_loader','SET')
                              OR pg_has_role(rolname,'pg_read_all_data','SET')
                              OR pg_has_role(rolname,'pg_write_all_data','SET'))""", (list(expected),))
    if {name: (limit, ok) for name, limit, ok in cur} != expected:
        raise ValueError("unexpected service privileges")
    cur.execute("""SELECT parent.rolname,child.rolname,m.admin_option,m.inherit_option,m.set_option
                   FROM pg_auth_members m JOIN pg_roles parent ON parent.oid=m.roleid
                   JOIN pg_roles child ON child.oid=m.member
                   WHERE parent.rolname=ANY(%s) OR child.rolname=ANY(%s)""", (growth, growth))
    if set(cur) != {(APP, login, False, False, True) for login, (_, allowed) in expected.items() if allowed}:
        raise ValueError("unexpected growth role membership")
    return expected


def verify_endpoint(cur, run):
    expected = _roles(cur)
    cur.execute("""SELECT FROM pg_proc p WHERE p.oid='da2_endpoint.authorized_run()'::regprocedure
                   AND p.prosecdef AND p.provolatile='s' AND p.prorettype='uuid'::regtype
                   AND p.proowner='taiko_db_admin'::regrole AND p.prolang=(SELECT oid FROM pg_language WHERE lanname='sql')
                   AND p.proconfig=ARRAY['search_path=pg_catalog']
                   AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=%s
                   AND has_function_privilege('da2_growth_app',p.oid,'EXECUTE')
                   AND has_schema_privilege('da2_growth_app','da2_endpoint','USAGE')""", (SCOPE,))
    if cur.fetchone() is None:
        raise ValueError("unexpected growth endpoint privileges")
    cur.execute("""SELECT FROM pg_class c WHERE c.oid='da2_endpoint.business_grant'::regclass
                   AND c.relowner='taiko_db_admin'::regrole AND c.relkind='r'
                   AND NOT EXISTS (SELECT FROM aclexplode(c.relacl) a WHERE a.grantee<>c.relowner)
                   AND NOT EXISTS (SELECT FROM pg_attribute a WHERE a.attrelid=c.oid AND cardinality(a.attacl)>0)""")
    if cur.fetchone() is None:
        raise ValueError("unexpected growth endpoint ACL")
    cur.execute("SELECT login,run_id::text FROM da2_endpoint.business_grant")
    if dict(cur) != dict.fromkeys(expected, run):
        raise ValueError("unexpected business grants")


def _policies(cur, secured, version):
    cur.execute("""SELECT c.relname,p.polname,p.polpermissive,p.polcmd,p.polroles::regrole[]::text,
                          pg_get_expr(p.polqual,p.polrelid),pg_get_expr(p.polwithcheck,p.polrelid)
                   FROM pg_class c JOIN pg_policy p ON p.polrelid=c.oid
                   WHERE c.relnamespace='growth'::regnamespace""")
    actual = {(name, policy): values for name, policy, *values in cur}
    app, loader = "{" + APP + "}", "{" + LOADER + "}"
    expected = {}
    for name in secured:
        key = (name, "pinned_run")
        # v6-v9 may already have received the production scope on their new tables.
        if version >= 10 or name in BASE_PINS or key in actual:
            expected[key] = [False, "*", app, PIN, PIN]
            if name in BASE_PINS and expected[key] != actual.get(key):
                raise ValueError("missing production growth pin on " + name)
        if name in CONTROL:
            expected[name, "closed_app"] = [True, "*", app, "true", None]
            expected[name, "closed_loader"] = [True, "*", loader, "true", None]
        else:
            check = RUNTIME if name == "makina_progress" else None
            expected[name, "runtime"] = [True, "*", app, RUNTIME, check]
    expected["rule_config", "load"] = [True, "*", loader, "true", None]
    if actual != expected:
        names = sorted({name for name, key in actual.keys() | expected.keys()
                        if actual.get((name, key)) != expected.get((name, key))})
        raise ValueError("missing growth RLS or unexpected policy on " + ",".join(names))


def _expected(tables, sequences):
    for name in tables - {"ledger_row", "difference"}:
        yield name, APP, "SELECT"
        if name not in READ:
            yield name, APP, "INSERT"
            if name not in APPEND:
                yield name, APP, "UPDATE"
                if name != "makina_goal_hint":
                    yield name, APP, "DELETE"
    for name in READ | {"difference", "ledger_row"}:
        yield name, LOADER, "SELECT"
        if name != "schema_history":
            yield name, LOADER, "INSERT"
    yield "partition", LOADER, "UPDATE"
    for name in sequences:
        yield name, APP, "USAGE"


def _grants(cur, tables, sequences):
    cur.execute("""SELECT nspowner::regrole::text,a.grantee::regrole::text,a.privilege_type
                   FROM pg_namespace n CROSS JOIN LATERAL aclexplode(n.nspacl) a
                   WHERE n.nspname='growth' AND (a.grantee<>n.nspowner OR a.is_grantable)""")
    if set(cur) != {(OWNER, APP, "USAGE"), (OWNER, LOADER, "USAGE")}:
        raise ValueError("unexpected growth schema privileges")
    cur.execute("""SELECT c.relname,a.attname,p.grantee::regrole::text,p.privilege_type,
                          p.is_grantable OR p.grantor<>c.relowner
                   FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid
                   CROSS JOIN LATERAL aclexplode(a.attacl) p
                   WHERE c.relnamespace='growth'::regnamespace""")
    if set(cur) != {("outbox", "status", APP, "UPDATE", False)}:
        raise ValueError("unexpected growth ACL on column")
    cur.execute("""SELECT c.relname,a.grantee::regrole::text,a.privilege_type,
                          a.is_grantable OR a.grantor<>c.relowner
                   FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) a
                   WHERE c.relnamespace='growth'::regnamespace AND a.grantee<>c.relowner""")
    actual = set()
    for name, role, mode, extra in cur:
        if extra:
            raise ValueError("unexpected growth ACL on " + name)
        actual.add((name, role, mode))
    for name, role, _ in sorted(actual ^ set(_expected(tables, sequences))):
        if name in sequences:
            if role == APP and name == "makina_visit_id_seq":
                raise ValueError("unexpected visit sequence grants")
            raise ValueError("unexpected growth ACL on sequence " + name)
        if role not in (APP, LOADER):
            raise ValueError("unrelated roles have growth grants on " + name)
        raise ValueError("unexpected growth table grants on " + name)


def verify_access(cur, version):
    secured = BASE_PINS.union(*(names for since, names in ADDITIONS.items() if since <= version))
    tables = secured | UNSCOPED
    sequences = SEQUENCES | ({"makina_visit_id_seq"} if version >= 6 else set())
    cur.execute("""SELECT relname,relkind,relrowsecurity,relowner='da2_growth_owner'::regrole AND NOT relforcerowsecurity
                   FROM pg_class
                   WHERE relnamespace='growth'::regnamespace AND relkind IN ('r','p','S','v','m','f')""")
    if set(cur) != ({(name, 'r', name in secured, True) for name in tables} |
                    {(name, 'S', False, True) for name in sequences}):
        raise ValueError("missing growth RLS or unexpected relation or owner")
    _policies(cur, secured, version)
    _grants(cur, tables, sequences)
