"""DA2 sizing evidence. Read only filesystem counters on the reviewed data volume."""
import argparse
import json
import os
from pathlib import Path

MIB = 1 << 20
SEGMENT = 16 * MIB
# All measurements and the outstanding proxies are explained in STORAGE_FOOTPRINT.md.
OTHER = 66_445_312 + 223_027_588 + 73_007_337 + 46_989_312 + 1_081_344 + 208_896 + 2_994_176
COMPACT = 4_486_356_992 + 623_247_360 - 189_816_832 + OTHER
CURRENT = 19_828_113_408 + 623_247_360
BASE = 883_527_994 + 208_066_415 + OTHER


def model(data, largest_index, free, temp_jobs, backlog, wal_daily, hours):
    terms = dict(relations=data, system=64 * MIB, query_temp=324_263_936 * temp_jobs,
                 local_wal=2 * 1024 * MIB, archive_backlog=backlog, single_reindex=largest_index)
    steady = sum(terms.values())
    peak = steady + 188_964_864
    wal_window = (wal_daily * hours + 24 * SEGMENT - 1) // (24 * SEGMENT) * SEGMENT
    return dict(bytes=terms, planned=steady, with_delta=peak, available=free,
                difference=None if free is None else free - peak, archive_window_wal=wal_window)


def main():
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("--scope", choices=["taiko-full"], required=True)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true", help="read volume counters, never write")
    p.add_argument("--temp-jobs", type=int, default=2)
    p.add_argument("--backlog-bytes", type=int, default=0)
    p.add_argument("--wal-bytes-day", type=int, required=True)
    p.add_argument("--hours", type=int, required=True)
    a = p.parse_args()
    if min(a.temp_jobs, a.backlog_bytes, a.wal_bytes_day, a.hours) < 0:
        p.error("negative capacity")
    root = Path("/data/disk")
    free = None
    if a.apply:
        if root.resolve(strict=True) != root or not root.is_mount():
            p.error("unexpected volume")
        fs = os.statvfs(root)
        free = fs.f_frsize * fs.f_bavail
    result = {}
    for name, data, idx in (("compact_candidate", COMPACT, 366_632_960), ("current_lab_envelope", CURRENT, 5_815_754_752)):
        result[name] = model(data, idx, free, a.temp_jobs, a.backlog_bytes, a.wal_bytes_day, a.hours)
    wal = result["compact_candidate"]["archive_window_wal"]
    print(json.dumps(dict(assumptions=vars(a), scenarios=result, candidate_base_proxy=BASE,
                          candidate_base_and_wal=BASE + wal, replacement_overlap=2 * BASE + wal,
                          production_authorized=False), indent=2))


if __name__ == "__main__":
    main()
