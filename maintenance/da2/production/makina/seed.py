"""Offline only. Emit one psql transaction for the approved public reference documents."""
import base64
import json
from pathlib import Path
import sys

REFERENCES = (
    "README.md", "_index.json", "catalog_constants.json", "ourtaiko_charts.json",
    "song_id2tjapath.json", "taiko_song_database.json", "twso_cn_data.json",
)


def seed(directory):
    public = json.loads(Path(__file__).with_name("public.json").read_text())
    print(r"""\set ON_ERROR_STOP on
BEGIN;
SET LOCAL ROLE da2_catalog_loader;
SET LOCAL search_path=pg_catalog;
SELECT run_id FROM catalog.release \gset""")
    for name in REFERENCES:
        path = directory / name
        if name not in public or path.is_symlink() or not path.is_file():
            raise ValueError(name)
        body = path.read_bytes()
        if not body or len(body) > 16 << 20 or b"\0" in body:
            raise ValueError(name)
        if name.endswith(".json") and not isinstance(json.loads(body), (list, dict)):
            raise ValueError(name)
        raw = base64.b64encode(body).decode("ascii")
        attribute = "convert_from(data,'UTF8')::jsonb" if name.endswith(".json") else "to_jsonb(convert_from(data,'UTF8'))"
        print(f"""WITH input AS (SELECT decode('{raw}','base64') AS data),
            added AS (INSERT INTO catalog.dataset(run_id,name,digest,byte_size,row_count,original_bytes)
                SELECT :'run_id','{name}',encode(sha256(data),'hex'),length(data),1,data FROM input
                ON CONFLICT DO NOTHING RETURNING run_id,name,original_bytes AS data)
            INSERT INTO catalog.item(run_id,name,ordinal,attributes)
                SELECT run_id,name,0,{attribute} FROM added;""")
    print("COMMIT;")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Supply the isolated public catalog reference directory")
    seed(Path(sys.argv[1]).resolve(strict=True))
