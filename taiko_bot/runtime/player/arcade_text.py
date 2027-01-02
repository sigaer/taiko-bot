"""Fold Han character variants for map lookups without changing display text."""
from importlib.resources import files


def _translation() -> dict[int, str]:
    data = files(__package__).joinpath("arcade_han.txt").read_text(encoding="utf-8")
    return {ord(source): target for line in data.splitlines() if not line.startswith("#")
            for source, target in line.split()}


_SIMPLIFIED = _translation()


def simplify(value: str) -> str:
    return value.translate(_SIMPLIFIED)
