"""PG16 canonical shape of every supported growth release, without reading any rows.

Reproduce with tests/da2/r2c_upgrade.py. It creates v5 using the main source,
then checks the intermediate releases via the normal migration mechanism.
Run with a pg_catalog-only search path. Object identifiers and sequence
positions are intentionally excluded so a restored database can be verified.
"""

_EXPECTED = {
    5: (523, 'f735022589cc90fcb4dbab8d216e8d8749aa60e3de09cbaeee4f508bbac4bac4'),
    6: (562, '0a9e8e4519e523c817725cdfaeee60a98750000993af6a50aaad9a8ff5474f31'),
    7: (631, '2bda961e4990afce66c869e9985a924c995d04f8de6146b370531fffa3349db8'),
    8: (641, '76f20d08531c2461b045f8ef4ba2a8402e1adb897476717a47c419aafd851464'),
    9: (654, '22bab2615390d05725e73a0ecaa4562737dc419c2a447d73dae5dbb01ee2ca85'),
    11: (655, 'e231913bec373bcd46289fcb0ec5ecbf5ea67c693af07f7377e759015da0a8a0'),
}
# v10 changes policies only. Verify those separately in growth_permissions.
_EXPECTED[10] = _EXPECTED[9]

_DEFINITIONS = """
WITH items(kind,definition) AS (
 SELECT 'column',json_build_array(c.relname,c.relpersistence,a.attnum,a.attname,
        format_type(a.atttypid,a.atttypmod),a.attnotnull,a.attidentity,a.attgenerated,
        a.attcollation::regcollation::text,pg_get_expr(d.adbin,d.adrelid))::text
 FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
 LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
 WHERE c.relnamespace='growth'::regnamespace AND c.relkind='r'
 UNION ALL
 SELECT 'constraint',json_build_array(c.relname,k.conname,k.convalidated,pg_get_constraintdef(k.oid))::text
 FROM pg_class c JOIN pg_constraint k ON k.conrelid=c.oid
 WHERE c.relnamespace='growth'::regnamespace
 UNION ALL
 SELECT 'index',json_build_array(pg_get_indexdef(c.oid),i.indisvalid,i.indisready,i.indislive)::text
 FROM pg_class c JOIN pg_index i ON i.indexrelid=c.oid WHERE c.relnamespace='growth'::regnamespace
 UNION ALL
 SELECT 'sequence',json_build_array(c.relname,s.seqtypid::regtype::text,s.seqstart,s.seqincrement,
        s.seqmax,s.seqmin,s.seqcache,s.seqcycle)::text
 FROM pg_class c JOIN pg_sequence s ON s.seqrelid=c.oid WHERE c.relnamespace='growth'::regnamespace
 UNION ALL
 SELECT 'trigger',json_build_array(c.relname,t.tgname,t.tgenabled,pg_get_triggerdef(t.oid))::text
 FROM pg_class c JOIN pg_trigger t ON t.tgrelid=c.oid WHERE c.relnamespace='growth'::regnamespace
   AND (NOT t.tgisinternal OR t.tgenabled<>'O')
)
SELECT count(*), encode(sha256(convert_to(string_agg(kind||definition,chr(10)
         ORDER BY kind COLLATE "C",definition COLLATE "C"),'UTF8')),'hex') FROM items
"""


def verify_definitions(cur, version):
    cur.execute(_DEFINITIONS)
    count, digest = cur.fetchone()
    if (count, digest) != _EXPECTED[version]:
        raise ValueError(f"unexpected growth definitions at v{version} ({count}, {digest})")
