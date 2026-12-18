"""Import the frozen plugin state once, without activating QQ."""
from ast import literal_eval
from pathlib import Path
from da2.groupmate import KEYS, day, encode, decode
from wave3 import RUN, require


def publish(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS control.groupmate_state(
        run_id uuid REFERENCES control.migration_run(run_id), name text, period text,
        payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object'), PRIMARY KEY(run_id,name,period));
        ALTER TABLE control.groupmate_state ENABLE ROW LEVEL SECURITY;
        DROP POLICY IF EXISTS bot_state ON control.groupmate_state;
        CREATE POLICY bot_state ON control.groupmate_state TO da2_control_app USING
        (run_id=da2_endpoint.authorized_run() AND session_user='taiko_bot')
        WITH CHECK(run_id=da2_endpoint.authorized_run() AND session_user='taiko_bot');
        GRANT SELECT,INSERT,UPDATE(payload) ON control.groupmate_state TO da2_control_app""")
    cur.execute('SELECT count(*) FROM control.groupmate_state WHERE run_id=%s', (RUN,))
    if cur.fetchone() != (0,):
        return
    base = Path('/home/sigaer/taiko/data/taiko_absorb')
    require(base.resolve(strict=True) == base and {p.name for p in base.iterdir()} <= KEYS)
    for path in sorted(base.iterdir()):
        require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 2**20)
        obj = literal_eval(path.read_text())
        cur.execute("""INSERT INTO control.groupmate_state(run_id,name,period,payload) VALUES(%s,%s,%s,%s)
            RETURNING payload""", (RUN, path.name, day(path.name,path.stat().st_mtime),encode(path.name,obj)))
        require(decode(path.name,cur.fetchone()[0]) == obj)
        print("verified plugin state",path.name,len(obj))
