"""Compare the authoritative scores captured under one update lease."""
from taiko_bot.dan_grades import DAN_GRADE_NAMES
from taiko_store import PublicationError

from .dojo_version import dojo_payload_version


def changes_image(identity, show_all, previous, *, render=None, **scores):
    """An optional image failure must not lose a successful score update."""
    try:
        if render is None:
            from .draw_dress import render_update_changes_image
            render = render_update_changes_image
        image = render(int(identity), show_all=show_all, previous_userdata=previous, **scores)
        if isinstance(image, bytes) and 0 < len(image) <= 16 * 1024**2:
            return image
    except Exception:
        return None
    return None


def capture_previous_userdata(store):
    store._require_lock(write=True)
    view = store.reader()
    try:
        previous = view.decoded()
    except FileNotFoundError:
        if view.manifest is not None and "current" in view.manifest["files"]:
            raise PublicationError("Committed previous score is unavailable") from None
        return None
    except (ValueError, UnicodeError):
        if view.manifest is not None:
            raise PublicationError("Committed previous score is invalid") from None
        return None  # The legacy writer permits a fresh full baseline here.
    return previous if isinstance(previous, dict) else None


def _dojo_number(value) -> int:
    if type(value) is int:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 2:
        return int(value)
    return -1


def _dojo_marks(dojo: dict) -> dict[int, int]:
    """Use the level list first, then normalized score rows for missing slots."""
    marks = {}
    scores = dojo.get("scores")
    if not isinstance(scores, list):
        scores = []
    for row in scores:
        if not isinstance(row, dict):
            continue
        grade = _dojo_number(row.get("dan_id"))
        mark = _dojo_number(row.get("level_mark"))
        if mark not in range(7):
            mark = _dojo_number(row.get("highscore_dan_result"))
        if grade in DAN_GRADE_NAMES and mark in range(7):
            marks[grade] = max(mark, marks.get(grade, 0))

    levels = dojo.get("levelList")
    if isinstance(levels, list):
        for grade, raw in enumerate(levels[:len(DAN_GRADE_NAMES)], start=1):
            mark = _dojo_number(raw)
            if mark in range(7):
                marks[grade] = mark
    return marks


def dan_promotion(previous, current):
    """Return a new highest grade or a gold upgrade of the highest passed grade."""
    dojo = current.get("dojo") if isinstance(current, dict) else None
    if not isinstance(dojo, dict):
        return None
    version = dojo_payload_version(dojo)
    if version is None:
        return None
    old_dojo = previous.get("dojo") if isinstance(previous, dict) else None
    old = _dojo_marks(old_dojo) if dojo_payload_version(old_dojo) == version else {}
    highest = max((grade for grade, mark in old.items() if mark > 0), default=0)
    for grade, mark in sorted(_dojo_marks(dojo).items(), reverse=True):
        new_highest = mark > 0 and grade > highest
        upgraded_to_gold = grade == highest and old.get(grade) in (1, 2, 3) and mark >= 4
        if new_highest or upgraded_to_gold:
            return {"grade": grade, "gold": mark >= 4}
    return None
