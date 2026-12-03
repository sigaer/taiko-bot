"""R1.8 scoring reference; frozen Core/M0–M3 retain their original settings."""
from sakura_taiko_core.chart.roll import compute_rating_roll_breakdown

ROLL_SPEED_IPS = 20
VERSION = 'bot-r1.8-scoring/20ips'


def score_ceiling(metadata):
    if not metadata:
        return None
    notes, points = metadata.get('max_combo'), metadata.get('initial_points')
    if type(notes) is not int or type(points) is not int or notes <= 0 or points <= 0:
        return None
    hits = compute_rating_roll_breakdown(metadata, ROLL_SPEED_IPS).effective_roll_hits
    return notes * points + hits * 100
