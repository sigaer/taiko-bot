"""Offline one-time import of preserved daily ability measurements.

Run as a maintenance process, pipe stdout into the standalone Taiko psql.
Unmatched identities and invalid days are reported separately. All retained
inputs are read-only. Neither service reads these directories at runtime.
"""
import argparse
from collections import Counter
from datetime import date, datetime
import json
from pathlib import Path
import re
import sys
from uuid import UUID


def emit(root, secondary):
    counts = Counter()
    for file in sorted(root.glob('*/daily-ability-*.json')):
        source = file.parent.name
        match = re.fullmatch(r'daily-ability-([a-z0-9-]{1,64})\.json', file.name)
        if secondary and source.isdecimal():
            continue
        if not match or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', source) or file.parent.is_symlink() or file.is_symlink():
            counts['invalid_path'] += 1
            continue
        ns = match[1]
        try:
            obj = json.loads(file.read_bytes())
            if obj['version'] != 1 or obj['namespace'] != ns or not isinstance(obj['days'], dict):
                raise ValueError('unexpected document')
        except (OSError, KeyError, TypeError, ValueError):
            counts['invalid_document'] += 1
            continue
        counts['documents'] += 1
        for day, row in obj['days'].items():
            try:
                if (date.fromisoformat(day).isoformat() != day or not isinstance(row['dimensions'], dict)
                        or not isinstance(row['rating'], (float, int))):
                    raise ValueError('unexpected measurement')
                datetime.fromisoformat(row['capturedAt'])
                value = json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            except (KeyError, TypeError, ValueError):
                counts['invalid_measurement'] += 1
                continue
            print(source, ns, day, value.replace('\\', '\\\\'), sep='\t')
            counts['days'] += 1
    print(dict(counts), file=sys.stderr)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    parser.add_argument('run', type=UUID)
    parser.add_argument('--non-numeric-only', action='store_true')
    parser.add_argument('--apply', action='store_true')
    opts = parser.parse_args()
    print(r"""\set ON_ERROR_STOP on
BEGIN;
CREATE TEMP TABLE incoming_daily(source_id text, namespace text, day date, payload jsonb) ON COMMIT DROP;
COPY incoming_daily FROM STDIN;""")
    emit(opts.root, opts.non_numeric_only)
    print(r'\.')
    print(f"""CREATE TEMP VIEW eligible_daily AS
 SELECT s.run_id,s.partition_key,s.source_id,i.namespace,i.day,i.payload
 FROM incoming_daily i JOIN score.source s USING(source_id)
 WHERE s.run_id='{opts.run}' AND s.current_present AND s.kind IN ('current_only','managed')
 AND EXISTS(SELECT FROM score.observation o WHERE (o.run_id,o.partition_key,o.source_id)=
   (s.run_id,s.partition_key,s.source_id) AND o.logical_name='current' AND coalesce(o.source_account,s.source_id)=s.source_id);
SELECT (SELECT count(*) FROM incoming_daily) AS input_rows,
 count(*) AS eligible_rows,count(DISTINCT source_id) AS active_sources FROM eligible_daily;
SELECT coalesce(d.payload->>'origin','missing') AS existing,e.payload->>'origin' AS retained,
 count(*) AS days,count(*) FILTER (WHERE e.payload?'bxx') AS detailed
 FROM eligible_daily e LEFT JOIN score.daily_measurement d USING(run_id,partition_key,source_id,namespace,day)
 GROUP BY 1,2 ORDER BY 1,2;
""")
    if not opts.apply:
        print('ROLLBACK;')
        return
    print("""-- A synthetic backfill must never supersede a real snapshot.
-- The ON CONFLICT predicate rechecks the row after concurrent writers.
INSERT INTO score.daily_measurement AS d(run_id,partition_key,source_id,namespace,day,payload)
 SELECT * FROM eligible_daily ORDER BY source_id,namespace,day
 ON CONFLICT(run_id,partition_key,source_id,namespace,day) DO UPDATE SET payload=EXCLUDED.payload
 WHERE d.payload->>'origin'='historical-snapshot' AND NOT (d.payload?'bxx')
  AND d.payload IS DISTINCT FROM EXCLUDED.payload
  AND (d.payload->>'capturedAt')::timestamptz <= (EXCLUDED.payload->>'capturedAt')::timestamptz;
SELECT count(*) FILTER (WHERE d.payload IS NULL) AS missing,
 count(*) FILTER (WHERE e.payload=d.payload) AS equal,
 count(*) FILTER (WHERE d.payload IS NOT NULL AND e.payload<>d.payload) AS preserved
 FROM eligible_daily e LEFT JOIN score.daily_measurement d USING(run_id,partition_key,source_id,namespace,day);
COMMIT;""")


if __name__ == '__main__':
    main()
