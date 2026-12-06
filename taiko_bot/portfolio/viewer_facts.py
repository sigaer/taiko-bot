"""Public evidence vocabulary. Each observation is scoped to one frozen action."""
import math
import re

from .crown import FIELDS as CROWN_COUNTERS, next_crown

AXES = ('stamina', 'speed', 'burst', 'rhythm', 'complex', 'accuracy_power')
CROWNS = tuple(CROWN_COUNTERS)
READY = ('ready_now', 'reasonable_stretch')
STATUSES = ('missing', 'insufficient_sample', 'low_confidence', 'not_applicable')
UINT = {'type': 'integer', 'minimum': 0}
NUMBER = {'type': 'number'}
RATIO = {'type': 'number', 'minimum': 0}
HASH = {'type': 'string', 'pattern': '^[a-f0-9]{64}$'}
VERSION = {'type': 'string', 'pattern': '^[A-Za-z0-9._/-]{1,64}$'}


def obj(fields):
    return dict(type='object', additionalProperties=False, required=list(fields), properties=fields)


def enum(*values):
    return {'enum': list(values)}


# Schemas and projections share the same field names, sources, and scalar bounds.
FACTS = {
    'pb': {
        'stableEstimate': ('v1_model', UINT), 'pbEstimate': ('v1_model', UINT),
        'v2PbEstimate': ('v2_model', UINT), 'v2StableEstimate': ('v2_model', UINT),
        'challengeModel': ('frozen_goal', enum('V1','V2')), 'challengeEstimate': ('challenge_model', UINT),
        'personalResidual': ('current_pb_minus_v1_pb', {'type': 'integer'}),
        'challengeGap': ('frozen_goal', UINT), 'challengeReadiness': ('b4', enum(*READY)),
        'cohort': ('rating_weighted_pb', obj(dict(players={'type':'integer','minimum':5}, ess={'type':'number','minimum':3}, q25=UINT, q50=UINT, q75=UINT))),
    },
    'flag': {
        'scorelineRevision': ('official_scoreline', HASH), 'peakLoad': ('flag_fit', RATIO),
        'localLoad': ('flag_fit', RATIO), 'completedBadges': ('flag_fit', UINT),
    },
    'specialist': {
        'weakMatch': ('training', {'type': 'boolean'}),
        'noteCount': ('tja_parser', UINT), 'tempoChanges': ('tja_parser', UINT),
        'denseSections': ('tja_parser', UINT), 'stableCoverage': ('timing_model', {'type':'number','minimum':0,'maximum':1}),
        'shortBursts': ('tja_parser', UINT), 'mixedCoverage': ('tja_parser', {'type':'number','minimum':0,'maximum':1}),
        'loadBasis': ('v2_model', enum('direct', 'similar')),
        'prerequisite': ('training', enum('demonstrated_complex_demand','observed_speed_floor')),
    },
    'crown': {
        'attained': ('score_record', enum('none', *CROWNS)), 'nextCrown': ('frozen_goal', enum(*CROWNS)),
        'condition': ('crown_rule', enum('pass_gauge', 'no_misses', 'all_good')),
        'bestScore': ('score_record', UINT), 'okCount': ('score_record', UINT), 'missCount': ('score_record', UINT),
        'support': ('crown_evaluator', enum('verified_attempts', 'core_assessment')),
    },
}


def measure(value, schema):
    if 'enum' in schema:
        return value if value in schema['enum'] else None
    kind = schema['type']
    if kind == 'boolean':
        return value if type(value) is bool else None
    if kind == 'string':
        return value if isinstance(value, str) and re.fullmatch(schema['pattern'], value) else None
    if kind == 'integer' and type(value) is not int:
        return None
    if type(value) not in (int, float) or not math.isfinite(value):
        return None
    return value if schema.get('minimum', value) <= value <= schema.get('maximum', value) else None


def _cohort(raw):
    distribution = raw.get('cohort') or {}
    n = measure(distribution.get('playerCount'), UINT)
    ess = measure(distribution.get('ESS'), RATIO)
    if raw.get('cohortSource') != 'local-userdata' or None in (n, ess):
        return None, 'missing'
    if n < 5 or ess < 3:
        return None, 'insufficient_sample'
    qs = [measure(distribution.get(k), UINT) for k in ('q25', 'q50', 'q75')]
    if (None in qs or sorted(qs) != qs or ess > n + 1e-8
            or distribution.get('quality') not in ('strong', 'limited')):
        return None, 'low_confidence'
    return dict(players=n, ess=ess, q25=qs[0], q50=qs[1], q75=qs[2]), 'available'


def _pb(action, raw, record):
    models = raw.get('models') or {}
    v1, v2 = (models.get(k) or {} for k in ('V1', 'V2'))
    current = measure(action.get('currentScore'), UINT)
    predicted = measure(v1.get('pb'), UINT)
    challenge = measure(action.get('challenge'), UINT)
    aggregate, status = _cohort(raw)
    values = dict(stableEstimate=v1.get('stable'), pbEstimate=predicted, v2PbEstimate=v2.get('pb'),
                  challengeReadiness=(raw.get('challengeB4') or {}).get('readiness'), cohort=aggregate)
    source = raw.get('challengeModel')
    values['v2StableEstimate'] = v2.get('stable')
    if challenge is not None and source in ('V1','V2'):
        values.update(challengeModel=source, challengeEstimate=(models.get(source) or {}).get('pb'))
    absent = {'cohort': status}
    if challenge is None:
        absent.update(dict.fromkeys(('challengeGap','challengeReadiness','challengeModel','challengeEstimate'), 'not_applicable'))
        values.pop('challengeReadiness')
    elif current is not None:
        values['challengeGap'] = challenge - current
    if predicted is not None and current is not None and current == record.get('high_score'):
        if v1.get('support') in ('strong', 'supported'):
            values['personalResidual'] = current - predicted
        else:
            absent['personalResidual'] = 'low_confidence'
    return values, absent


def _specialist(action, raw):
    fit = raw.get('fit') or {}
    observed = raw.get('parserObservation') or {}
    bound = measure(raw.get('sourceHash'), HASH)
    if observed and (not bound or (observed.get('sourceHash'), observed.get('chartId')) != (bound, action['chart_id'])):
        raise ValueError('conflicting frozen chart observation')
    axis = raw.get('dimension')
    # R2.2 froze the producer's measured counts in its formatted fit evidence.
    # Accept only its known numeric prefixes, never publish arbitrary fit text.
    text = fit.get('evidence') if bound and raw.get('model') == 'full-catalog-v2' else None
    def captured(pattern):
        match = re.match(pattern, text) if isinstance(text, str) else None
        return int(match[1]) if match else None

    dense = captured(r'持续密集段 (\d{1,5}) 处，共 ') if axis == 'stamina' else None
    bursts = observed.get('shortBursts')
    if bursts is None and axis == 'burst':
        bursts = captured(r'有 (\d{1,5}) 组短爆发，分布在 ')
    stable = captured(r'整谱稳定练习覆盖 (\d{1,3})%，最后四分之一 ') if axis == 'accuracy_power' else None
    prerequisite = None
    if axis == 'complex' and fit.get('trainingMode') == '巩固':
        prerequisite = 'demonstrated_complex_demand'
    elif (axis in ('speed', 'burst') and raw.get('model') == 'full-catalog-v2'
          and fit.get('source') == 'direct' and fit.get('demandSource') != 'similar'):
        prerequisite = 'observed_speed_floor'
    diagnosis = axis in AXES and 'weak_dimensions' in action
    unassessed = raw.get('model') in ('single-axis-r3', 'public-foundation-r3')
    return dict(noteCount=observed.get('noteCount'), tempoChanges=observed.get('tempoChanges'),
                shortBursts=bursts, denseSections=dense, stableCoverage=stable/100 if stable is not None else None,
                mixedCoverage=fit.get('mixedCoverage') if bound and axis == 'complex' else None,
                loadBasis=fit.get('source'),
                weakMatch=axis in action['weak_dimensions'] if diagnosis and not unassessed else None,
                prerequisite=prerequisite), {'weakMatch': 'not_applicable'} if unassessed else {}


def project_facts(action, record):
    raw = action['evidence'].get('details') or {}
    module = action['module']
    scope = (action['evidence'].get('b4') or {}).get('action') or {}
    if 'canonicalChartId' in scope and scope['canonicalChartId'] != action.get('chart_id'):
        raise ValueError('action evidence belongs to another chart')
    if module in ('pb', 'flag') and 'target_score' in scope and scope['target_score'] != action['target']:
        raise ValueError('action evidence belongs to another target')
    absent = {}
    if module == 'pb':
        values, absent = _pb(action, raw, record)
    elif module == 'flag':
        fit = raw.get('flagChallengeFit') or {}
        if 'scoreline' in raw and raw['scoreline'] != action['target']:
            raise ValueError('scoreline differs from frozen goal')
        values = dict(scorelineRevision=scope.get('sourceHash'), peakLoad=fit.get('peakLoad'),
                      localLoad=fit.get('localLoad'), completedBadges=fit.get('completedCount'))
    elif module == 'specialist':
        values, absent = _specialist(action, raw)
    else:
        kind = action['kind']
        next_kind = next_crown(record)
        attained = {'clear':'none', 'full_combo':'clear', 'dondaful_combo':'full_combo'}.get(next_kind)
        if record.get('dondaful_combo_cnt', 0) and measure(record['dondaful_combo_cnt'], UINT):
            attained = 'dondaful_combo'
        if attained is not None and next_kind != kind:
            raise ValueError('frozen crown counters conflict with goal')
        ready = (action['evidence'].get('b4') or {}).get('actionability', {}).get('readiness')
        core = raw.get('core') or {}
        support = 'verified_attempts' if ready in READY else 'core_assessment' if core.get('kind') == kind else None
        values = dict(attained=attained, nextCrown=kind, condition=dict(zip(CROWNS, ('pass_gauge','no_misses','all_good'))).get(kind),
                      bestScore=record.get('high_score'), okCount=record.get('ok_cnt'), missCount=record.get('ng_cnt'),
                      support=support if attained is not None else None)
    facts = {}
    for key, (source, schema) in FACTS[module].items():
        value = values.get(key)
        if schema.get('type') != 'object':
            value = measure(value, schema)
        facts[key] = dict(source=source, status='available' if value is not None else absent.get(key, 'missing'),
                          value=value)
    return facts


def freeze_parser_observation(action, entry):
    """Capture compact existing parser outputs after selection, before storage."""
    details = action['evidence']['details']
    timing = entry.get('timing') or {}
    source = measure(details.get('sourceHash'), HASH)
    if (not source or entry.get('error') or entry.get('id') != action['chart_id']
            or entry.get('sourceHash') != source or timing.get('sourceHash') != source):
        return
    commands = timing.get('timingChanges')
    burst = entry.get('burst') or {}
    details['parserObservation'] = dict(chartId=entry['id'], sourceHash=source, noteCount=timing.get('notes'),
        tempoChanges=sum(c.get('type') == 'BPMCHANGE' for c in commands) if isinstance(commands,list) else None,
        shortBursts=burst.get('count') if burst.get('sourceHash') == source else None)
