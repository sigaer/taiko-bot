"""Reproduce strict JSON Schemas and synthetic (never real-player) Viewer examples."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT), str(ROOT/'tests/recommendation_pilot')]


def obj(properties):
    return dict(type='object', additionalProperties=False, required=list(properties), properties=properties)


def schemas():
    string = {'type': 'string'}
    nullable_int = {'type': ['integer', 'null']}
    card = obj(dict(actionId={'type': 'string', 'pattern': '^[a-f0-9]{64}$'}, chartId=string, title=string,
                    difficulty={'enum': ['简单', '普通', '困难', '鬼', '里']}, stars={'type': 'integer'},
                    lines={'type': 'array', 'items': string}, module={'enum': ['pb', 'flag', 'specialist', 'crown']},
                    kind=string, status=string, goal=string, currentScore=nullable_int, target=nullable_int,
                    scoreGap=nullable_int, challenge=nullable_int, trainingStage={'type': ['string', 'null']}))
    identity = dict(schemaVersion={'const': 1}, batchId={'type': 'string', 'pattern': '^[a-f0-9]{32}$'})
    header = {'$schema': 'https://json-schema.org/draft/2020-12/schema'}
    snapshot = dict(header, title='RecommendationPortfolioSnapshot v1', **obj(dict(identity,
        sourcePublicationId={'type': 'string', 'pattern': '^[a-f0-9]{32}$'},
        sourceSequence={'type': 'integer', 'minimum': 0}, fingerprint={'type': 'string', 'pattern': '^[a-f0-9]{64}$'},
        generatedAt={'type': 'string', 'format': 'date-time'}, catalogRevision=string, cohortRevision=string,
        modules=obj({m: dict(type='array', maxItems=4, items={'allOf': [card, {'properties': {'module': {'const': m}}}]})
                     for m in ('pb', 'flag', 'specialist', 'crown')}))))
    scalar = {'type': ['number', 'string', 'boolean']}
    by_module = dict(pb=('scoreCeiling', 'referenceRollIPS', 'stableSource'),
                     flag=('observedRank', 'targetRank', 'scoreline', 'rollSpeedIPS', 'band', 'scoreGap', 'overallLoad'),
                     specialist=('dimension', 'stage', 'trainingMode', 'load', 'referenceLoad', 'demand', 'actual'),
                     crown=('kind', 'gap', 'index'))
    evidence = {k: scalar for keys in by_module.values() for k in ('readiness', *keys)}
    detail = dict(header, title='RecommendationPortfolioAction v1', **obj(dict(identity,
        card=card, reason=string, confidence=string, summary=string,
        evidenceDetails=dict(type='object', additionalProperties=False, properties=evidence),
        lifecycle=dict(type='object', additionalProperties=False, properties={'field': scalar, 'threshold': scalar}),
        weakDimensions={'type': 'array', 'items': string})))
    detail['allOf'] = [dict(
        **{'if': {'properties': {'card': {'properties': {'module': {'const': m}}}}}},
        then={'properties': {'evidenceDetails': {'propertyNames': {'enum': ['readiness', *keys]}}}})
        for m, keys in by_module.items()]
    return snapshot, detail


def generate(output):
    from copy import deepcopy
    from viewer_bridge_fixtures import frozen_material
    from taiko_bot.portfolio.batch_selection import select, select_display
    from taiko_bot.portfolio.presentation import project_viewer
    from taiko_bot.portfolio.viewer_detail import project_detail
    from taiko_bot.portfolio.viewer_contract import snapshot, detail
    from taiko_bot.portfolio.acceptance import digest
    material = frozen_material()
    actions = select_display(material['candidatePool'], dict(index=0, assignedIds=[], invalidated=[],
                            activeIds=[a['actionId'] for a in select(material['candidatePool'], set())]))
    # No account identifier, raw scores or real batch fingerprint is read to make these examples.
    batch = dict(batchId='b'*32, sourcePublicationId='a'*32, sourceSequence=24,
                 fingerprint=digest({'synthetic': True}), generatedAt='2026-12-01T00:00:00+00:00',
                 catalogRevision=material['catalogRevision'], cohortRevision=material['cohortRevision'],
                 displayActions=deepcopy(actions))
    values = (*schemas(), snapshot(project_viewer(batch)), detail(batch['batchId'], project_detail(actions[0])))
    names = ('recommendation-portfolio-snapshot-v1.schema.json', 'recommendation-portfolio-action-v1.schema.json',
             'snapshot.example.json', 'action.example.json')
    output.mkdir(parents=True, exist_ok=True)
    for name, value in zip(names, values):
        (output/name).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n')


if __name__ == '__main__':
    generate(ROOT/'docs/recommendation-r22/viewer-bridge')
