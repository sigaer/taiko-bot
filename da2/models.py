"""Resolve installed algorithm and retained catalog versions, never load executable model code from SQL."""

from .runtime import run_id, session
from .db import transaction


def register_growth(conn, run, files):
    """Bind the original seed bytes to the same release, before daily refreshes."""
    from .catalog import seed_revision
    from taiko_bot.offline.fingerprint import artifact_identity, growth_digest

    with transaction(conn, "catalog", "loader") as cur:
        # SLIM stores the songs as rows. Re-serializing them loses input bytes.
        cur.execute("SELECT revision FROM catalog.release WHERE run_id=%s", (run,))
        if cur.fetchone() != (seed_revision(files),):
            raise ValueError("growth inputs do not match the seeded catalog")
        # The optional alias dataset is deliberately outside the release digest.
        cur.execute(
            "SELECT original_bytes FROM catalog.dataset WHERE run_id=%s AND name='song_alias.json'",
            (run,),
        )
        alias = cur.fetchone()
        if not alias or bytes(alias[0]) != files.get("song_alias.json"):
            raise ValueError("growth aliases do not match the seeded catalog")
        artifact = artifact_identity()
        revision = growth_digest(artifact, lambda label: files[label.rsplit("/", 1)[-1]])
        cur.execute(
            "INSERT INTO catalog.growth_model VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
            (run, artifact, revision),
        )
        cur.execute(
            "SELECT artifact_identity,model_revision FROM catalog.growth_model WHERE run_id=%s", (run,)
        )
        if cur.fetchone() != (artifact, revision):
            raise ValueError("immutable growth model registration changed")
        return revision


def active_growth():
    from taiko_bot.offline.fingerprint import artifact_identity

    with session("catalog", readonly=True) as cur:
        cur.execute(
            "SELECT model_revision,artifact_identity FROM catalog.growth_model WHERE run_id=%s", (run_id(),)
        )
        row = cur.fetchone()
        if not row:
            raise ValueError("missing growth revision")
        if row[1] != artifact_identity():
            raise ValueError("installed growth artifact changed")
        return row[0]


def register_rating(conn, run, runtime):
    """Register a built, pinned Viewer calculator from the release pipeline."""
    from hashlib import sha256
    import importlib.util
    import json
    from .relations import unique
    from .db import install, SQL

    spec = importlib.util.spec_from_file_location("pinned_calculator", runtime / "calculate.py")
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    raw = (runtime / "Constants/cached_computing_parameters.json").read_bytes()
    digest = sha256(raw).hexdigest()
    artifact = engine.artifact_identity()
    params = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    model = (engine.MODEL, artifact, digest)
    engine.verify_calibration(dict(model=model[0], artifact=artifact, digest=digest, values=params))
    install(conn, "catalog", SQL / "catalog.sql")
    with transaction(conn, "catalog", "loader") as cur:
        cur.execute(
            "INSERT INTO catalog.rating_model VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (run, *model, raw),
        )
        if cur.rowcount:
            cur.executemany(
                "INSERT INTO catalog.rating_parameter VALUES (%s,%s,%s)",
                [(run, k, v) for k, v in params.items()],
            )
        if _rating(cur, run) != dict(model=model[0], artifact=artifact, digest=digest, values=params):
            raise ValueError("immutable calibration changed")
    return dict(
        artifact=artifact, calibration=digest, model=engine.MODEL, parameters=len(params), byte_size=len(raw)
    )


def _rating(cur, run):
    cur.execute(
        "SELECT model,artifact_hash,calibration_hash FROM catalog.rating_model WHERE run_id=%s", (run,)
    )
    row = cur.fetchone()
    if not row:
        raise ValueError("missing calibration")
    cur.execute("SELECT name,value FROM catalog.rating_parameter WHERE run_id=%s", (run,))
    return dict(model=row[0], artifact=row[1], digest=row[2], values=dict(cur))


def rating():
    with session("catalog", readonly=True) as cur:
        return _rating(cur, run_id())
