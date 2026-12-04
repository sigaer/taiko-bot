"""Recommendation goal identity and display categories, without weekly planning."""
from importlib.resources import files
import json


CONFIG = json.loads(files(__package__).joinpath('preferences.v1.json').read_text(encoding='utf-8'))
LEVELS = ('daily', 'growth', 'stretch')


def level(spec):
    action = spec.get('action') or {}
    if spec['category'] in ('discovery', 'replay'):
        return 'daily'
    if (action.get('trainingStage') == '挑战' or action.get('readiness') == 'reasonable_stretch'
            or (action.get('module') == 'crown' and spec.get('after') == 3)):
        return 'stretch'
    if action.get('trainingStage') == '进阶':
        return 'growth'
    if action.get('trainingStage') == '巩固' or action.get('readiness') == 'ready_now':
        return 'daily'
    return 'growth'


def goal_key(spec):
    # A new batch can carry the same goal. Compare its predicate independently
    # of the receipt so a player cannot cycle a discarded goal back in.
    return (spec['chart'], spec['category'], spec['kind'], spec.get('after'),
            (spec.get('predicate') or {}).get('kind'),
            json.dumps((spec.get('predicate') or {}).get('lifecycle'), sort_keys=True))
