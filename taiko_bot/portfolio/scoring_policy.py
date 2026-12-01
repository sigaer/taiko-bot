"""Apply the R2 fixed roll reference inside a dedicated calculation process."""
from contextlib import contextmanager


@contextmanager
def offline_roll_policy():
    from sakura_taiko_core.recommendation import estimator
    from taiko_bot.recommendation_pilot.scoring_r18 import ROLL_SPEED_IPS
    cap, roll = estimator.ROLL_SPEED_CAP, estimator._roll_speed_from_chart_evidence
    estimator.ROLL_SPEED_CAP = float(ROLL_SPEED_IPS)
    estimator._roll_speed_from_chart_evidence = lambda *args, **kwargs: float(ROLL_SPEED_IPS)
    try:
        yield
    finally:
        estimator.ROLL_SPEED_CAP, estimator._roll_speed_from_chart_evidence = cap, roll
