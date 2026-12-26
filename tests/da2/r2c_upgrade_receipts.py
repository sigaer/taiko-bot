"""Measure real historical receipt reads separately from business settlement."""
from importlib.util import module_from_spec, spec_from_file_location
from statistics import median
import sys
from time import perf_counter_ns

from da2.slim import repository


def previous(tree):
    spec = spec_from_file_location(f"da2.slim.r2c_{tree.name}", tree / "da2/slim/repository.py")
    module = module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def seed(cur, size, count):
    source = f"rec-{size}-{count}"
    cur.execute("""INSERT INTO da2_slim.score_source(id,kind,region,extra)
                   VALUES (%s,'real','cn','{"current_present":true}')""",
                (source,))
    # One complete current plus the corresponding history delta per publication.
    cur.execute("""WITH scores AS MATERIALIZED (
            SELECT jsonb_build_object('songs',jsonb_agg(jsonb_build_object(
              'song_no',n,'level',4,'high_score',850000+n,'stage_cnt',20+n,
              'clear_cnt',n,'full_combo_cnt',n/3,'update_datetime','2027-01-05T00:00:00Z')),
              '_meta',jsonb_build_object('full',true)) AS data FROM generate_series(1,%s) n
        ), materials AS MATERIALIZED (
            SELECT 'current' AS name,'full' AS kind,data FROM scores UNION ALL
            SELECT 'history/data_qa.json','delta','{"_meta":{"full":false},"songs":[]}'::jsonb
        ), objects AS MATERIALIZED (
            SELECT *,encode(sha256(convert_to(data::text,'UTF8')),'hex') AS digest,
                    octet_length(data::text) AS length FROM materials
        ), series AS (SELECT n,lpad(to_hex(n),32,'0') AS id FROM generate_series(1,%s) n)
        INSERT INTO da2_slim.score_snapshot(source_id,snapshot_key,kind,payload)
        SELECT %s,'runtime:'||id||':'||name,kind,
               jsonb_build_object('data',data,'origin',jsonb_build_object('source','runtime',
                'logical_name',name,'commit_id',id,'sequence',n,'parent',lpad(to_hex(n-1),32,'0'),
                'current_present',true,'deleted',false,'visible',true,
                'content_sha256',digest,'content_bytes',length,
                'parent_object',encode(sha256(convert_to(id,'UTF8')),'hex')))
        FROM objects CROSS JOIN series""", (size, count, source))
    cur.execute("UPDATE da2_slim.score_source SET last_snapshot_key=%s WHERE id=%s",
                (f"runtime:{count:032x}:current", source))
    cur.execute("ANALYZE da2_slim.score_snapshot")
    return source


def compare(admin, tree, round2):
    from hashlib import sha256
    original, prior = previous(tree), previous(round2)
    with admin() as conn, conn.cursor() as cur:
        for size, count in ((50, 52), (380, 52), (380, 156), (380, 260), (380, 1825), (1500, 260)):
            source = seed(cur, size, count)
            times = [[], []]
            for sample in range(8):
                parents = []
                for index, module in enumerate((original, repository)):
                    start = perf_counter_ns()
                    parents.append(module.receipt(cur, source, f"{count - sample - 1:032x}"))
                    times[index].append((perf_counter_ns() - start) / 1e6)
                assert parents[0] == parents[1] and len(parents[0]["files"]) == 2
            print("Parent receipt", size, count, "median ms, main / candidate",
                  *(round(median(values[1:]), 3) for values in times), flush=True)
            first = f"{count - 1:032x}"
            live = sha256(f"{count:032x}".encode()).hexdigest()
            stored = parents[0]["files"]["current"]["sha256"]
            # Test the two names of the nearest superseded Hiroba object.
            times = [[], []]
            for sample in range(8):
                for index, module in enumerate((prior, repository)):
                    start = perf_counter_ns()
                    assert all(module.names_object(cur, source, first, name) for name in (live, stored))
                    times[index].append((perf_counter_ns() - start) / 1e6)
            print("Hiroba names", size, count, "median ms, round2 / candidate",
                  *(round(median(values[1:]), 3) for values in times), flush=True)
            conn.rollback()
