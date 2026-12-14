"""Read-only per-domain seals. No SQLite connection to a production file."""
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
from hashlib import sha256, file_digest
import json
import os
from pathlib import Path
import re
import stat
from zoneinfo import ZoneInfo

import host
from policy import ORDER, require, digest

R = Path("/home/sigaer/taiko")
P = Path("/home/sigaer/.taiko-owner-review/BOT-R2.2/段位样式/状态")
Z = ZoneInfo("Asia/Shanghai")
ROOTS = {
    "Score": R / "userdata", "Portfolio": P, "Makina": R / "storage/makina",
    "Control": R / "storage/data/feature_handler", "Catalog": R / "songs",
    "Operations": R / "data", "Config": R / "config.json",
}


def now():
    return datetime.now(Z).isoformat()


def check():
    units = host.status()
    host.safe(units)
    require(all(units[k]["ActiveState"] == "inactive" for k in ORDER), "unit active")
    require(not set(host.PORTS.values()).intersection(host.listeners()), "listener active")
    require(not os.path.lexists(host.CRON), "cron active")
    hits = host.candidates()
    review = Path("/root/da2-window-20261214/reader.json")
    if review.exists():
        require(review.stat().st_uid == 0 and not review.stat().st_mode & 0o077, "reader review")
        for pid, sig in json.loads(review.read_text()).items():
            if hits.get(pid) == ["argv"] and digest(Path("/proc", pid, "cmdline").read_bytes()) == sig:
                del hits[pid]
    require(set(hits) == set(host.cwd_fingerprints(hits)), "potential writers")
    for path in ROOTS.values():
        require(path.resolve(strict=True) == path and os.statvfs(path).f_flag & os.ST_RDONLY,
                "source not read-only")


def paths(domain):
    if domain == "Practice":
        root = ROOTS["Score"]
        yield from sorted((root / ".taiko-publications").glob("*/practice-evidence.sqlite3*"))
        return
    root = ROOTS[domain]
    if root.is_file():
        yield root
        return
    for folder, dirs, files in os.walk(root, onerror=lambda e: fail()):
        dirs.sort()
        if domain == "Operations" and Path(folder) == root:
            dirs[:] = [d for d in dirs if d not in ("admin_backups", "bind_migration_backups")]
        for name in sorted(files):
            if domain == "Score" and name.startswith("practice-evidence.sqlite3"):
                continue
            yield Path(folder) / name


def fail():
    raise ValueError("unreadable source")


def stamp(ns):
    return datetime.fromtimestamp(ns / 1e9, Z).isoformat() if ns else None


def hash_one(path):
    s = path.lstat()
    if stat.S_ISLNK(s.st_mode):
        return path, s, None
    require(stat.S_ISREG(s.st_mode), "special file")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NOATIME), "rb") as f:
        part = file_digest(f, "sha256").digest()
        end = os.fstat(f.fileno())
    require((s.st_ino, s.st_size, s.st_mtime_ns) == (end.st_ino, end.st_size, end.st_mtime_ns),
            "source drift")
    return path, s, part


def hashed(source):
    with ThreadPoolExecutor(max_workers=12) as pool:
        while batch := list(islice(source, 256)):
            yield from pool.map(hash_one, batch)


def files(domain):
    started = now()
    h = sha256()
    count = size = links = newest = sqlite = sidecars = latest_db = latest_head = 0
    for path, s, part in hashed(paths(domain)):
        if part is None:
            links += 1
            continue
        h.update(os.fsencode(path) + b"\0" + part)
        count += 1
        size += s.st_size
        newest = max(newest, s.st_mtime_ns)
        if path.name.endswith((".db", ".sqlite3")):
            sqlite += 1
            latest_db = max(latest_db, s.st_mtime_ns)
        if path.name.endswith(("-wal", "-shm", "-journal")):
            sidecars += 1
        if path.name in ("head.json", "HEAD", "HEAD.json"):
            latest_head = max(latest_head, s.st_mtime_ns)
    return dict(started=started, ended=now(), files=count, bytes=size, sha256=h.hexdigest(),
                links_skipped=links, latest_mtime=stamp(newest), sqlite=sqlite, sidecars=sidecars,
                latest_sqlite_mtime=stamp(latest_db), latest_head_mtime=stamp(latest_head))


def connect(kind):
    import pymysql
    require(kind in ("runtime", "viewer"), "identity")
    path = Path("/etc/taiko-" + kind + ".env")
    require(path.resolve() == path and path.stat().st_uid == 0 and not path.stat().st_mode & 0o077,
            "configuration permissions")
    cfg = {k: v.strip().strip('"').strip("'") for k, _, v in
           (line.partition("=") for line in path.read_text().splitlines()) if k.startswith("TAIKO_DB_")}
    require((cfg["TAIKO_DB_HOST"], cfg["TAIKO_DB_PORT"], cfg["TAIKO_DB_NAME"]) ==
            ("127.0.0.1", "3306", "taiko"), "legacy target")
    return pymysql.connect(host="127.0.0.1", port=3306, user=cfg["TAIKO_DB_USER"],
                           password=cfg["TAIKO_DB_PASSWORD"], connect_timeout=3,
                           read_timeout=20, autocommit=True, charset="utf8mb4")


def sql_domain(table):
    for name, regex in (
        ("Community", "forum_|web_support"), ("UGC", "ugc_|chart_"),
        ("Annual", "web_annual_|web_beta_"), ("Admin", "web_admin_|web_daily_visitors|web_user_daily_activity"),
        ("Product", "web_player_|web_growth_|web_data_sync_|web_taiko_open_api_|web_account_titles"),
        ("Score", "taiko_source_lifecycle|taiko_manual_creations|web_song_locks"),
        ("Control", "web_hiroba_credentials"),
    ):
        if re.match(regex, table):
            return name
    return "Identity"


def mysql():
    result = {"started": now(), "visible_other_sessions": {}, "domains": {}, "status": {}}
    for kind in ("runtime", "viewer"):
        with connect(kind) as db, db.cursor() as cur:
            cur.execute("""SELECT COUNT(*) FROM information_schema.processlist WHERE id<>CONNECTION_ID()
                        AND (db='taiko' OR user=SUBSTRING_INDEX(CURRENT_USER(),'@',1))""")
            result["visible_other_sessions"][kind] = cur.fetchone()[0]
            require(not result["visible_other_sessions"][kind], "other Taiko session")
            if kind == "runtime":
                continue
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
            try:
                cur.execute("SELECT VERSION(),NOW(6),@@global.gtid_mode")
                result["version"], result["db_clock"], result["gtid"] = map(str, cur.fetchone())
                cur.execute("""SELECT table_name,engine FROM information_schema.tables
                            WHERE table_schema='taiko' ORDER BY table_name""")
                tables = cur.fetchall()
                require(len(tables) == 88 and all(engine == "InnoDB" for _, engine in tables),
                        "schema drift")
                result["tables"] = len(tables)
                for name, _ in tables:
                    require(re.fullmatch("[a-z0-9_]+", name), "table")
                    group = result["domains"].setdefault(sql_domain(name), {"started": now(), "tables": {}})
                    cur.execute("SELECT * FROM taiko.`" + name + "`")
                    columns = [r[0] for r in cur.description]
                    dates = [i for i, k in enumerate(columns) if k.endswith("_at") and
                             k not in ("expires_at", "scheduled_at", "retry_at")]
                    latest = ""
                    hashes = []
                    for row in cur:
                        hashes.append(sha256(repr(row).encode()).digest())
                        for i in dates:
                            if isinstance(row[i], datetime):
                                latest = max(latest, str(row[i]))
                    checksum = digest(repr(columns).encode() + b"\0" + b"".join(sorted(hashes)))
                    group["tables"][name] = dict(rows=len(hashes), sha256=checksum, latest=latest or None)
                    group["ended"] = now()
                    if name in ("web_annual_summary_jobs", "taiko_source_lifecycle",
                                "taiko_manual_creations", "web_data_sync_logs"):
                        cur.execute("SELECT status,COUNT(*) FROM taiko.`" + name + "` GROUP BY status")
                        result["status"][name] = {k if re.fullmatch("[a-zA-Z_-]{1,40}", k or "") else "other": v
                                                   for k, v in cur.fetchall()}
            finally:
                db.rollback()
    for group in result["domains"].values():
        group["sha256"] = digest(json.dumps(group["tables"], sort_keys=True).encode())
        group["rows"] = sum(t["rows"] for t in group["tables"].values())
    result["ended"] = now()
    return result


def capture(confirmed):
    if not confirmed:
        print("dry-run: inactive services + 7 read-only roots, 88 InnoDB tables, aggregate hashes only")
        return
    check()
    print(json.dumps({"MySQL": mysql()}), flush=True)
    for domain in ("Portfolio", "Practice", "Makina", "Control", "Config", "Catalog", "Score", "Operations"):
        print(json.dumps({domain: files(domain)}), flush=True)
    check()
    print(json.dumps({"rechecked": now()}))
