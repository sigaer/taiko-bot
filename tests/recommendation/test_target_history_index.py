"""Target recommendation hands Core an indexed play history, not a full scan per candidate."""
from dataclasses import dataclass
from importlib import import_module

import pytest

MODULES = ("taiko_bot.offline.target_recommend",
           "taiko_bot.runtime.player.center.recommendation_support.target_recommend")


@dataclass(frozen=True)
class Sample:
    identity: tuple
    vector: tuple
    level: int = 4
    accuracy_rate: float = 0.9
    accuracy_power: float = 9.0
    const_value: float = 8.0


@dataclass(frozen=True)
class Profile:
    samples: list


@pytest.mark.parametrize("name", MODULES)
@pytest.mark.parametrize("count", (12, 300))
def test_score_targets_index_a_long_history_and_keep_its_order(monkeypatch, name, count):
    module = import_module(name)
    estimator = import_module(name.rsplit(".", 1)[0] + ".score_estimator")
    samples = [Sample(("song", index, 4), (index / count,) * 8) for index in range(count)]
    seen = {}

    def reach(profile, candidates):
        seen["samples"] = profile.samples
        return {}

    monkeypatch.setattr(estimator, "build_score_estimator_profile", lambda *args, **kwargs: Profile(samples))
    monkeypatch.setattr(estimator, "estimate_target_reach_batch", reach)
    for helper, value in (("_build_best_entry_map", {}), ("_load_candidate_charts", []), ("_load_song_title_keys", {}),
                          ("_load_song_star_map", {}), ("_load_rating_support", ({}, {}, []))):
        monkeypatch.setattr(module, helper, lambda *args, _value=value, **kwargs: _value)
    if hasattr(module, "compute_target_recommendations_from_userdata"):
        result = module.compute_target_recommendations_from_userdata({"songs": []}, "goku")
    else:
        monkeypatch.setattr(module, "_load_userdata", lambda *args: {"songs": []})
        result = module.compute_target_recommendations_for_user("1", "goku")
    assert result.rows == [] and not result.is_enough
    assert list(seen["samples"]) == samples
    # Short histories stay a plain list; the index only pays off on long ones.
    assert hasattr(seen["samples"], "evidence_pool") is (count >= 128)
