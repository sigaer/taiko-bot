"""Normalize optional profile fields without altering the captured publication."""


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _text(*choices, limit):
    for raw in choices:
        if isinstance(raw, str) and raw.strip():
            return " ".join(raw.split())[:limit]
    return ""


def profile_fields(data):
    profile = _mapping(data.get("profile"))
    costume = _mapping(profile.get("gameCostume"))
    name = _text(costume.get("mydon_name"), profile.get("mydon_name"), limit=64)
    if not name and data.get("songs"):
        name = "太鼓玩家"
    title = _text(costume.get("title"), profile.get("title"), limit=64)
    show = costume.get("is_disp_dan_on", profile.get("is_disp_dan_on"))
    costume = dict(costume, mydon_name=name, title=title,
                   is_disp_dan_on=show in (True, 1, "1", "true"),
                   dan_name=_mapping(costume.get("dan_name")))
    return dict(profile, gameCostume=costume)


def clean_record(data):
    """Keep absent incremental sections absent so they don't reset earlier data."""
    record = dict(data)
    for key in ("profile", "achievement", "dojo"):
        if key in record and not isinstance(record[key], dict):
            record.pop(key)
    if "profile" in record:
        profile = record["profile"]
        if "gameCostume" in profile:
            profile = dict(profile, gameCostume=_mapping(profile["gameCostume"]))
        record["profile"] = profile
    if "dojo" in record:
        dojo = dict(record["dojo"])
        for key in ("scores", "levelList"):
            if key in dojo and not isinstance(dojo[key], list):
                dojo.pop(key)
        record["dojo"] = dojo
    if "songs" in data:
        songs = data["songs"]
        if not isinstance(songs, list):
            record.pop("songs")
        elif any(not isinstance(row, dict) for row in songs):
            record["songs"] = [row for row in songs if isinstance(row, dict)]
    return record
