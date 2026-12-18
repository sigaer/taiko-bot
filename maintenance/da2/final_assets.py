"""Publish only chart and referenced audio files selected by the active PG catalog."""
import argparse
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import pwd
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1]), "/opt/taiko-da2/current/lib/python3.11/site-packages"]
from wave3 import admin, RUN, require
from wave3_verify import verify_grants

BASE = Path("/opt/taiko-da2/final-1214/charts")
SOURCES = {name: (Path("/opt/taiko-da2/runtime/charts") / name).resolve()
           for name in ("ese", "ourtaiko")}


def checked(root, rel, types):
    path = root / rel
    require(not Path(rel).is_absolute() and ".." not in path.parts and path.suffix.lower() in types)
    require(path.resolve() == path)
    return path if path.is_file() else None


def files(rows):
    charts = tracks = 0
    output = {}
    for source, rel in rows:
        if not rel:
            continue
        root = SOURCES[source]
        chart = checked(root, rel, {".tja"})
        if chart is None:
            continue
        charts += 1
        output[BASE / source / rel] = chart
        match = re.search(r"^\s*WAVE\s*:(.+?)\s*$", chart.read_text("utf-8-sig", errors="replace"), re.I | re.M)
        if match:
            audio = checked(chart.parent, match[1].strip(), {".ogg", ".mp3", ".wav", ".opus"})
            if audio:
                tracks += 1
                output[BASE / source / audio.relative_to(root)] = audio
    print("PG references", len(rows), "charts", charts, "audio", tracks, "unique bytes",
          sum(p.stat().st_size for p in output.values()), flush=True)
    return output


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--source", type=Path, help="Prepared chart tree for initial installation")
    args = parser.parse_args()
    if args.apply and args.source is None:
        parser.error("Initial installation requires an independent --source")
    if args.source:
        for name in SOURCES:
            SOURCES[name] = (args.source / name).resolve(strict=True)
            require(not SOURCES[name].is_relative_to(BASE))
    require(sys.flags.isolated and Path("/etc/taiko-da2/maintenance").is_file())
    with closing(admin()) as conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        verify_grants(cur)
        cur.execute("""SELECT coalesce(attributes->>'resource_source','ese'),attributes->>'tja_path'
            FROM catalog.item WHERE run_id=%s AND name='song_data.json' ORDER BY ordinal""", (RUN,))
        entries = files(cur.fetchall())
    if args.apply:
        require(BASE.resolve() == BASE and not BASE.exists())
        gid = pwd.getpwnam("taiko-viewer").pw_gid
        dirs = {p for dest in entries for p in dest.parents if p.is_relative_to(BASE)}
        for folder in sorted(dirs):
            folder.mkdir(mode=0o750)
            os.chown(folder, 0, gid)
        for dest, source in entries.items():
            data = source.read_bytes()
            with dest.open("xb") as f:
                os.fchown(f.fileno(), 0, gid)
                os.fchmod(f.fileno(), 0o440)
                f.write(data)
            require(sha256(dest.read_bytes()).digest() == sha256(data).digest())
        print("published and verified", len(entries))


if __name__ == "__main__":
    main()
