"""One Bot process owns the groupmate dictionaries. Retain past days as separate rows."""
from datetime import datetime
import json
from zoneinfo import ZoneInfo

from .runtime import run_id, session

DAILY = {'record_taiko1', 'record_taiko2'}
KEYS = DAILY | {'group_switch', 'list_protect'}


def day(name, stamp=None):
    if name not in KEYS:
        raise ValueError('unexpected groupmate key')
    if name not in DAILY:
        return 'persistent'
    zone = ZoneInfo('Asia/Shanghai')
    value = datetime.now(zone) if stamp is None else datetime.fromtimestamp(stamp, zone)
    return value.date().isoformat()


def encode(name, value):
    if name not in KEYS or not isinstance(value, dict) or not all(type(k) is int for k in value):
        raise ValueError('unexpected groupmate state')
    for item in value.values():
        if name == 'list_protect':
            if not isinstance(item, set) or any(type(i) is not int for i in item):
                raise ValueError('invalid protection list')
        elif type(item) is not (bool if name == 'group_switch' else int):
            raise ValueError('invalid entry')
    return json.dumps(value, default=sorted, sort_keys=True)


def decode(name, value):
    result = {int(k): set(v) if name == 'list_protect' else v for k, v in value.items()}
    encode(name, result)
    return result


def load(name, reset_daily=True):
    if name in DAILY and not reset_daily:
        return {}
    with session('control', readonly=True) as cur:
        cur.execute("""SELECT payload FROM control.groupmate_state
          WHERE run_id=%s AND name=%s AND period=%s""", (run_id(), name, day(name)))
        row = cur.fetchone()
    return decode(name, row[0]) if row else {}


def dump(name, value):
    with session('control') as cur:
        cur.execute("""INSERT INTO control.groupmate_state(run_id,name,period,payload)
            VALUES(%s,%s,%s,%s::jsonb) ON CONFLICT(run_id,name,period)
            DO UPDATE SET payload=excluded.payload""", (run_id(), name, day(name), encode(name, value)))


# Official QQ groups keep one row per group, plus one row per group and day for
# the counters. Openids replace the integer accounts of the OneBot plugin.
def load_official(group, period):
    with session('control', readonly=True) as cur:
        cur.execute("""SELECT payload FROM control.groupmate_state
          WHERE run_id=%s AND name=%s AND period=%s""", (run_id(), 'official/' + group, period))
        row = cur.fetchone()
    return row[0] if row else {}


def dump_official(group, period, payload):
    if not group or not isinstance(payload, dict):
        raise ValueError('invalid official group state')
    with session('control') as cur:
        cur.execute("""INSERT INTO control.groupmate_state(run_id,name,period,payload)
            VALUES(%s,%s,%s,%s::jsonb) ON CONFLICT(run_id,name,period)
            DO UPDATE SET payload=excluded.payload""",
                    (run_id(), 'official/' + group, period, json.dumps(payload, ensure_ascii=False)))
