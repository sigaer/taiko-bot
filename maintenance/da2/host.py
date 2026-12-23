"""Linux observation and strictly enumerated service transitions."""
import json
import os
from pathlib import Path
import re
import subprocess
import time

from policy import ORDER, WATCH, SHARED, PORTS, START, STOP, digest, require

CTL = "/usr/bin/systemctl"
CRON = Path("/etc/cron.d/taiko-admin-backup")
KNOWN = set(ORDER + WATCH + SHARED) | {
    "taiko-da2@.service", "taiko-da2-read.service", "taiko-da2-compute.service",
    "taiko-da2-account.service",
    "taiko-da2-freeze.service", "taiko-da2-pg.service", "taiko-da2-watch.service", "taiko-da2-watch.timer",
    "taiko-da2-backup.service", "taiko-da2-backup.timer",
    "taiko-heap-budget.timer", "taiko-heap-budget.service", "taiko-memory-monitor.service",
    "ourtaiko-mirror-sync.service", "ourtaiko-mirror-sync.timer", "openclaw-taiko-read@.service"}
PROPS = ("Id LoadState ActiveState SubState MainPID FragmentPath DropInPaths Job KillMode "
         "RequiredBy RequisiteOf BoundBy ConsistsOf PropagatesStopTo OnFailure OnSuccess "
         "Conflicts Requires Wants Triggers TriggeredBy NeedDaemonReload").split()


def command(*argv):
    return subprocess.run(argv, check=True, capture_output=True, text=True,
                          timeout=75, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}).stdout


def status():
    raw = command(CTL, "show", "--property=" + ",".join(PROPS), *ORDER, *WATCH, *SHARED)
    rows = [dict(line.split("=", 1) for line in part.splitlines()) for part in raw.strip().split("\n\n")]
    units = {r["Id"]: r for r in rows}
    require(set(units) == set(ORDER + WATCH + SHARED), "unit set changed")
    for unit in ORDER:
        r = units[unit]
        require(r["LoadState"] == "loaded" and r["FragmentPath"] == "/etc/systemd/system/" + unit
                and r["NeedDaemonReload"] == "no" and not r["Job"], unit + " definition or job")
        require(not unit.endswith(".service") or r["KillMode"] == "control-group", unit + " kill mode")
        for prop in ("RequiredBy", "RequisiteOf", "BoundBy", "ConsistsOf", "PropagatesStopTo",
                     "OnFailure", "OnSuccess", "TriggeredBy"):
            require(not r[prop], unit + " dependency " + prop)
        require(set(r["Conflicts"].split()) <= {"shutdown.target"} and
                set((r["Requires"] + " " + r["Wants"]).split()) <= {
                    "system.slice", "sysinit.target", "network-online.target", "tmp.mount", "taiko-da2-pg.service"},
                unit + " dependency drift")
        require(set(r["Triggers"].split()) <= set(WATCH), unit + " triggers")
    return units


def scope_id(units):
    files = {}
    for unit in ORDER:
        for name in [units[unit]["FragmentPath"], *units[unit]["DropInPaths"].split()]:
            path = Path(name)
            require(path.resolve(strict=True) == path and path.is_file(), "unit file path")
            files[name] = digest(path.read_bytes())
    files["release"] = str(Path("/opt/taiko-bot/current").resolve(strict=True))
    return digest(json.dumps(files, sort_keys=True).encode())


def extras():
    names = set()
    for verb in ("list-units", "list-unit-files"):
        rows = command(CTL, verb, "--all", "--plain", "--no-legend", "--no-pager",
                       "--type=service,socket,path,timer,scope")
        names.update(line.split()[0] for line in rows.splitlines() if line.strip())
    return sorted(n for n in names - KNOWN if re.search("taiko|hiroba|viewer|makina|da2", n, re.I))


def listeners():
    found = {}
    for row in command("/usr/bin/ss", "-Hlntup").splitlines():
        port = int(row.split()[4].rsplit(":", 1)[1])
        if port in PORTS.values() or port in (5225, 37566):
            found.setdefault(port, []).extend(map(int, re.findall(r"pid=(\d+)", row)))
    return found


def candidates():
    """Do not export argv, paths, account names or data. Match outside systemd as well."""
    hits = {}
    for p in Path("/proc").glob("[0-9]*"):
        if int(p.name) == os.getpid():
            continue
        try:
            cwd = os.readlink(p / "cwd")
            args = (p / "cmdline").read_bytes().lower()
            group = (p / "cgroup").read_text()
            reason = set()
            if re.search(rb"taiko_bot|taiko_store|taiko-forum|taiko_viewer|/opt/taiko-bot|"
                         rb"taiko[-_]annual|/home/sigaer/taiko/|hiroba|makina|taiko-bot/scripts", args):
                reason.add("argv")
            if cwd == "/home/sigaer/taiko" or cwd.startswith("/home/sigaer/taiko/"):
                reason.add("cwd")
            if any("/" + u in group for u in ORDER + WATCH):
                reason.add("cgroup")
            for fd in (p / "fd").iterdir():
                try:
                    target = os.readlink(fd)
                    if target.startswith(("/home/sigaer/taiko/", "/home/sigaer/.taiko-owner-review/",
                                          "/home/sigaer/taiko-open-resources/")):
                        flags = (p / "fdinfo" / fd.name).read_text().split("flags:")[1].split()[0]
                        if int(flags, 8) & os.O_ACCMODE:
                            reason.add("write-fd")
                except (FileNotFoundError, ProcessLookupError):
                    continue
            if reason:
                hits[p.name] = sorted(reason)
        except (FileNotFoundError, ProcessLookupError):
            continue
    return hits


def safe(units):
    require(all(units[u]["ActiveState"] == "active" for u in SHARED), "shared service degraded")
    require(all(units[u]["ActiveState"] == "inactive" and not units[u]["Job"] for u in WATCH),
            "unexpected activation or maintenance job")
    require(not extras(), "unreviewed unit or transient worker")


def transition(step, scope):
    stopping = step in STOP
    for unit in STOP.get(step, START.get(step, ())):
        require(unit in ORDER, "out of scope")
        units = status()
        safe(units)
        require(scope_id(units) == scope, "unit drift")
        before, after = ("active", "inactive") if stopping else ("inactive", "active")
        if units[unit]["ActiveState"] != after:
            require(units[unit]["ActiveState"] == before, unit + " unexpected state")
            command(CTL, "--job-mode=fail", "stop" if stopping else "start", unit)
        units = status()
        safe(units)
        require(units[unit]["ActiveState"] == after, unit + " transition incomplete")
        if stopping:
            require(not int(units[unit].get("MainPID", 0)), unit + " residual PID")
            require(PORTS.get(unit) not in listeners(), unit + " residual listener")
        elif unit in PORTS:
            for _ in range(30):
                pids = listeners().get(PORTS[unit], [])
                if pids and all("/" + unit in Path(f"/proc/{pid}/cgroup").read_text() for pid in pids):
                    break
                time.sleep(1)
            else:
                raise ValueError(unit + " listener owner")


def mysql_zero(config):
    # Dedicated observer only, separate from the logins being counted.
    import pymysql
    users = config["users"]
    require(isinstance(users, list) and len(set(users)) >= 2 and
            all(re.fullmatch("[A-Za-z0-9_]{1,32}", u) for u in users), "DB account scope")
    with pymysql.connect(host="127.0.0.1", port=3306, user=config["observer"],
                         password=config["password"], connect_timeout=3, read_timeout=5,
                         autocommit=True) as db, db.cursor() as cur:
        cur.execute("""SELECT @@server_uuid, SUBSTRING_INDEX(CURRENT_USER(),'@',1),
          EXISTS(SELECT 1 FROM information_schema.user_privileges
          WHERE privilege_type='PROCESS' AND grantee=CONCAT(QUOTE(SUBSTRING_INDEX(CURRENT_USER(),'@',1)),
          '@',QUOTE(SUBSTRING_INDEX(CURRENT_USER(),'@',-1)))),
          EXISTS(SELECT 1 FROM information_schema.schemata WHERE schema_name='taiko')""")
        server, observer, visible, schema = cur.fetchone()
        require(server == config["server_uuid"] and observer == config["observer"]
                and observer not in users and visible and schema, "insufficient DB visibility")
        cur.execute("""SELECT COUNT(*) FROM information_schema.processlist
                    WHERE id<>CONNECTION_ID() AND (db='taiko' OR user IN %s)""", (tuple(users),))
        require(cur.fetchone()[0] == 0, "Taiko MySQL sessions remain")
        cur.execute("""SELECT COUNT(*) FROM performance_schema.metadata_locks
                       WHERE object_schema='taiko' AND lock_status IN ('GRANTED','PENDING')""")
        require(cur.fetchone()[0] == 0, "Taiko metadata locks remain")


def cwd_fingerprints(hits):
    # Only idle shells and the independent adb server can be classified by an operator.
    identities = {}
    for pid, reasons in hits.items():
        proc = Path("/proc") / pid
        if reasons == ["cwd"] and os.readlink(proc / "exe") in ("/usr/bin/bash", "/usr/bin/adb", "/opt/android-sdk/platform-tools/adb"):
            started = (proc / "stat").read_text().rsplit(")", 1)[1].split()[19]
            identities[pid] = digest(started.encode() + b"\0" + (proc / "cmdline").read_bytes())
    return identities


def frozen(config, reviewed):
    for sample in range(2):
        if sample:
            time.sleep(30)
        units = status()
        safe(units)
        require(not os.path.lexists(CRON), "backup cron still installed")
        for u in ORDER:
            require(units[u]["ActiveState"] == "inactive", u + " active")
            cg = Path("/sys/fs/cgroup/system.slice") / u / "cgroup.events"
            require(not cg.exists() or "populated 0" in cg.read_text(), u + " cgroup")
        require(not set(PORTS.values()).intersection(listeners()), "Taiko listener")
        require("openclaw-taiko-read.sock" not in command("/usr/bin/ss", "-Hxl"), "reader socket")
        hits = candidates()
        require(set(hits) == set(reviewed) and cwd_fingerprints(hits) == reviewed,
                "unresolved process or file handle")
        mysql_zero(config)
