"""Public V1 recommendation dimensions and the legacy Core boundary."""
ORDINARY_BASES = ("rating", "big_song", "stamina", "speed", "accuracy_power", "rhythm", "complex")


def normalize_recommendation_basis(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("unsupported ordinary recommendation basis")
    basis = "big_song" if value == "daigouryoku" else value
    if basis not in ORDINARY_BASES:
        raise ValueError(f"unsupported ordinary recommendation basis: {value}")
    return basis


def recommendation_core_key(value: str) -> str:
    basis = normalize_recommendation_basis(value)
    return "daigouryoku" if basis == "big_song" else basis
