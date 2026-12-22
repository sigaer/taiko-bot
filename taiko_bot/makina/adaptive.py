"""Recommendation goal identity and display categories, without weekly planning."""
from .rule_config import read
import json


CONFIG = read('preferences.v1.json')
def goal_key(spec):
    # A new batch can carry the same goal. Compare its predicate independently
    # of the receipt so a player cannot cycle a discarded goal back in.
    return (spec['chart'], spec['category'], spec['kind'], spec.get('after'),
            (spec.get('predicate') or {}).get('kind'),
            json.dumps((spec.get('predicate') or {}).get('lifecycle'), sort_keys=True))
