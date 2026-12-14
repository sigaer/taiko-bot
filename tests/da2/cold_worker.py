"""Cold R3 calculation from a public catalog, synthetic charts and synthetic play records."""

from da2 import catalog, compute
from da2.db import laboratory
from uuid import uuid4
from pathlib import Path
import os
import json
import time
import gzip
import hashlib
import sys
from taiko_bot.portfolio.catalog_structure import SCHEMA, OFFICIAL
from taiko_bot.portfolio.acceptance import digest
import subprocess
from datetime import datetime, timedelta


def worker():
    from taiko_bot.portfolio.worker import execute

    def guard(event, args):
        if event in ("socket.connect", "sqlite3.connect"):
            raise AssertionError("unexpected legacy connection")
        if event == "open" and isinstance(args[0], (str, bytes)):
            path = os.fsdecode(args[0])
            if path.startswith(("/home/sigaer/taiko/", os.environ["TAIKO_CENTER_ROOT"] + "/")):
                raise AssertionError("unexpected business file")

    sys.addaudithook(guard)
    result = execute(json.load(sys.stdin))
    print(json.dumps([a["actionId"] for a in result["candidatePool"]]))


def main():
    if sys.argv[1:] == ["--worker"]:
        worker()
        sys.exit(0)
    run = str(uuid4())
    root = Path(os.environ["DA2_TEST_SOCKET"]) / "unmounted"
    songs = root / "songs"
    if os.environ["DA2_TEST_DB"] == "da2_offline_test" or root.exists():
        raise ValueError("use a synthetic QA database with an absent legacy directory")
    public = Path(sys.argv[1]).resolve(strict=True)
    files = {n: (public / n).read_bytes() for n in catalog.FILES + catalog.OPTIONAL}
    with laboratory() as c:
        revision = catalog.seed(c, run, files)
        os.environ["TAIKO_DA2_RUN_ID"] = run
        os.environ["TAIKO_CENTER_ROOT"] = str(root)
        from taiko_bot.portfolio.catalog_projection import charts_for

        charts = [
            r
            for r in charts_for(catalog.songs(), catalog.raw_songs())
            if r["course"] == 4 and (r["notes"] or 0) > 100
        ][:96]
        header = dict(
            schema=SCHEMA,
            official=dict(source=OFFICIAL, complete=True),
            count=len(charts),
            algorithm="v1",
            catalogRevision=revision,
        )
        from taiko_bot.portfolio.catalog_structure import measure

        def simulate(row):
            n = row["notes"]
            tja = (
                "TITLE:sample\nBPM:"
                + str(152 + row["song"] % 18)
                + "\nCOURSE:Oni\nLEVEL:"
                + str(row["stars"])
                + "\n#START\n"
                + ("11221122,\n" * (n // 8))
                + ("1" * (n % 8))
                + ",\n#END\n"
            ).encode()
            rev = hashlib.sha256(tja).hexdigest()
            item = measure(row, tja, rev)
            if "error" in item:
                raise ValueError(item["error"])
            return dict(row, sourceHash=rev, **item)

        lines = b"".join(json.dumps(simulate(row)).encode() + b"\n" for row in charts)
        footer = dict(dataHash=hashlib.sha256(lines).hexdigest())
        index = gzip.compress(json.dumps(header).encode() + b"\n" + lines + json.dumps(footer).encode())
        compute.seed(
            c,
            run,
            {
                root / "inputs/catalog.json": (
                    "document",
                    json.dumps({"structureIndex": str(root / "seed.gz")}).encode(),
                ),
                root / "seed.gz": ("index", index),
            },
        )
    when = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d 10:00:00")
    current = dict(
        songs=[
            dict(
                song_no=str(r["song"]),
                level=r["course"],
                high_score=888800 + i * 500,
                good_cnt=r["notes"] - 36,
                ok_cnt=34,
                update_datetime=when,
                highscore_datetime=when,
                ng_cnt=2,
                combo_cnt=r["notes"] // 2,
                stage_cnt=5,
                clear_cnt=4,
                full_combo_cnt=0,
                dondaful_combo_cnt=0,
                pound_cnt=12,
                best_score_rank=4,
            )
            for i, r in enumerate(charts[:65])
        ],
        _meta={"source": "wahlap", "source_account": "sample"},
        profile={},
        achievement={},
    )
    from taiko_bot.portfolio.r3_quality_scores import RANK_KEYS, metadata

    md = metadata(songs)
    for i, row in enumerate(current["songs"]):
        lines = md[int(row["song_no"]), row["level"]]["rating_scores"]
        row["best_score_rank"] = 6 if i % 4 else 5
        row["high_score"] = lines[RANK_KEYS[row["best_score_rank"] - 1]] - 1000 - (i % 5) * 1000
    request = dict(
        policy="r3-v1",
        root=str(root),
        songs=str(songs),
        current=current,
        publication="b" * 32,
        fingerprint=digest(current),
        observed_at=time.time() - 5,
        player="sample",
    )

    def cold():
        output = subprocess.check_output(
            [sys.executable, "-B", __file__, "--worker"], input=json.dumps(request).encode()
        )
        return json.loads(output)

    a, b = cold(), cold()
    if not a or a != b or root.exists():
        raise AssertionError("inconsistent cold start")
    print(
        json.dumps(
            dict(
                records=len(current["songs"]),
                charts=len(charts),
                candidates=len(a),
                ordered_action_hash=digest(a),
                identical=True,
            )
        )
    )


if __name__ == "__main__":
    main()
