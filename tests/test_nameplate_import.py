from io import BytesIO
import json
from pathlib import Path
import subprocess

from PIL import Image
import pytest

from taiko_bot.offline.nameplate_import import MODULE_MARKER, parse_nameplate_assets, validate_png


def service(rows):
    encoded = json.dumps(rows).replace(': true', ': !0').replace(': false', ': !1')
    return MODULE_MARKER + " var o=" + encoded + ';},"./next"'


def test_shared_official_images_keep_game_ids_and_dan_variants():
    base = "https://taiko-file.gzheyoukeji.com/tk/dev/material/title/"
    rows = [{"id": plate_id, "special": True, "icon": base + "shared.png", "dan_icon": base + "shared_dan.png"}
            for plate_id in (100, 101, 102)]
    assets = parse_nameplate_assets(service(rows))
    assert set(assets) == {f"{prefix}{plate_id}.png" for plate_id in (100, 101, 102)
                           for prefix in ("name_plate_", "name_plate_dani_")}
    assert assets["name_plate_101.png"] == assets["name_plate_100.png"]


def test_collaboration_plate_uses_equipped_background_id():
    base = "https://taiko-file.gzheyoukeji.com/title/"
    assets = parse_nameplate_assets(service([
        {"id": 947, "rarity": 14, "special": True,
         "icon": base + "sister.png", "dan_icon": base + "sister_dan.png"},
        {"id": 1418, "rarity": 69, "special": True,
         "icon": base + "2025.png", "dan_icon": base + "2025_dan.png"},
    ]))
    assert set(assets) == {"name_plate_14.png", "name_plate_dani_14.png",
                           "name_plate_69.png", "name_plate_dani_69.png"}
    assert assets["name_plate_14.png"].endswith("/sister.png")


def test_titles_of_one_event_may_share_a_background():
    base = "https://taiko-file.gzheyoukeji.com/title/"
    rows = [{"id": title_id, "rarity": 87, "icon": base + "rain.png", "dan_icon": base + "dan_rain.png"}
            for title_id in (1550, 1551)]
    assert set(parse_nameplate_assets(service(rows))) == {"name_plate_87.png", "name_plate_dani_87.png"}
    rows[1]["icon"] = base + "other.png"
    with pytest.raises(ValueError, match="Conflicting nameplate ID"):
        parse_nameplate_assets(service(rows))


@pytest.mark.parametrize("rarity", ["14", -1, 10001, True])
def test_special_plate_rejects_invalid_background_id(rarity):
    with pytest.raises(ValueError, match="Invalid nameplate ID"):
        row = {"id": 947, "special": True}
        if rarity is not None:
            row["rarity"] = rarity
        parse_nameplate_assets(service([row]))


@pytest.mark.parametrize("rows", [
    [{"id": "../escape", "icon": "https://bad.example/a", "dan_icon": ""}],
    [{"id": 1, "icon": "https://bad.example/a", "dan_icon": ""}],
    [{"id": 1, "icon": f"https://taiko-file.gzheyoukeji.com/{name}",
      "dan_icon": "https://taiko-file.gzheyoukeji.com/b"} for name in ("a", "c")],
])
def test_bad_mapping_rejected(rows):
    with pytest.raises(ValueError):
        parse_nameplate_assets(service(rows))


def test_valid_png_and_invalid_downloads():
    stream = BytesIO()
    Image.new("RGBA", (556, 127)).save(stream, format="PNG")
    assert validate_png(stream.getvalue()) == (556, 127)
    for raw in (b"not a png", b"\x89PNG\r\n\x1a\n" + b"x" * (2 * 1024 * 1024)):
        with pytest.raises(ValueError):
            validate_png(raw)


def test_nameplate_scope_updates_plate_and_total_archives_only(tmp_path):
    import hashlib
    import os
    import zipfile
    source = tmp_path / "source"
    output = tmp_path / "archives"
    for name in ("fonts", "templates", "icons", "cover", "dress", "name_plate", "name_plate_dani", "fumens"):
        folder = source / "assets" / name
        folder.mkdir(parents=True)
        (folder / "fixture.txt").write_text(name)
    output.mkdir()
    untouched = output / "taiko-bot-dress-assets.zip"
    untouched.write_bytes(b"unchanged")
    script = Path(__file__).resolve().parents[1] / "scripts/build_open_resource_archives.sh"
    subprocess.run(["bash", str(script), "nameplate"], env={**os.environ,
                   "TAIKO_SOURCE_ROOT": str(source), "TAIKO_OPEN_RESOURCE_DIR": str(output)},
                   check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    assert untouched.read_bytes() == b"unchanged"
    assert {path.name for path in output.glob("*.zip")} == {
        "taiko-bot-dress-assets.zip", "taiko-bot-nameplate-assets.zip", "taiko-bot-assets.zip"}
    with zipfile.ZipFile(output / "taiko-bot-nameplate-assets.zip") as archive:
        assert "name_plate/fixture.txt" in archive.namelist()
        assert "name_plate_dani/fixture.txt" in archive.namelist()
        assert "dress/fixture.txt" not in archive.namelist()
    with zipfile.ZipFile(output / "taiko-bot-assets.zip") as archive:
        assert "name_plate/fixture.txt" in archive.namelist()
        assert "dress/fixture.txt" in archive.namelist()

    # Existing installs index their archives without rebuilding the zip files.
    assert not untouched.with_suffix(".zip.sha256").exists()

    def verify(archive):
        stat = archive.stat()
        stamp = f"{stat.st_dev}:{stat.st_ino}:{stat.st_size}:{stat.st_mtime_ns}:{stat.st_ctime_ns}"
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        sidecar = archive.with_suffix(".zip.sha256")
        assert sidecar.read_text().strip() == f"{stamp} {digest}"
        assert sidecar.stat().st_mode & 0o004

    for name in ("taiko-bot-nameplate-assets.zip", "taiko-bot-assets.zip"):
        verify(output / name)
    for _ in range(2):
        before = {p: p.stat().st_mtime_ns for p in output.iterdir()}
        subprocess.run(["bash", str(script), "metadata"],
                       env={**os.environ, "TAIKO_SOURCE_ROOT": str(tmp_path / "absent"),
                            "TAIKO_OPEN_RESOURCE_DIR": str(output)}, check=True, timeout=30)
        assert all(path.stat().st_mtime_ns == mtime for path, mtime in before.items())
        verify(untouched)


@pytest.mark.parametrize('dan', [False, True])
def test_equipped_sister_plate_reaches_actual_personal_renderer(tmp_path, monkeypatch, dan):
    import importlib
    from PIL import ImageDraw, ImageFont
    module = importlib.import_module('taiko_bot.runtime.player.center.display_support.draw_dress')
    monkeypatch.setattr(module, 'NAME_PLATE_DIR', tmp_path)
    plain = tmp_path / 'name_plate_14.png'
    ranked = tmp_path / 'name_plate_dani_14.png'
    with Image.new('RGBA', (556, 90), (20, 220, 80, 255)) as image:
        image.save(plain)
    with Image.new('RGBA', (556, 90), (60, 80, 230, 255)) as image:
        image.save(ranked)
    badge = tmp_path / 'badge.png'
    with Image.new('RGBA', (20, 20), (240, 120, 0, 255)) as image:
        image.save(badge)
    monkeypatch.setattr(module, '_pick_dan_badge', lambda value: badge)
    costume = {'titleplate_id': 14, 'title': 'Sister', 'mydon_name': 'Synthetic',
               'is_disp_dan_on': dan, 'dan_name': {'grade': 1, 'level': 1}}
    assert module._pick_name_plate(costume, use_dan_plate=dan) == (ranked if dan else plain)
    with Image.new('RGBA', (499, 1100)) as image:
        module.draw_player_info(image, ImageDraw.Draw(image), {'profile': {'gameCostume': costume}},
                                1., 1., ImageFont.load_default(), 1, (255,255,255), (0,0,0))
        # Background pixels away from text establish that the plate was pasted.
        assert image.getpixel((80, 950)) == ((60,80,230,255) if dan else (20,220,80,255))
