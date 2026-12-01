"""Revalidate sealed PB/FLAG targets on the same player's exact score snapshot."""
from dataclasses import replace
from datetime import datetime

from taiko_bot.recommendation_pilot.actionability_r18 import target_action
from taiko_bot.recommendation_pilot.cohort_confidence_r19 import cohort_summary

from .contracts import plain
from . import pb


def _current_scope(snapshot, chart, original, action):
    scope = action.evidence.b4.get('action', {})
    old = original['evidence'].get('b4', {}).get('action', {})
    return (scope.get('profile') == snapshot.fingerprint and scope.get('region') == 'CN'
            and scope.get('catalogRevision') == snapshot.catalog_revision
            and scope.get('scoreRevision') == snapshot.fingerprint
            and scope.get('portfolioRevision') == snapshot.publication
            and scope.get('canonicalChartId') == chart.chart_id == old.get('canonicalChartId')
            and scope.get('sourceHash') and scope['sourceHash'] == old.get('sourceHash')
            and original['kind'] == action.kind)


def _retained_pb(snapshot, chart, original, action):
    stable, challenge = original['target'], original['challenge']
    if (type(stable) is not int or original['lifecycle'] != {'field':'high_score', 'threshold':stable}
            or (challenge is not None and (type(challenge) is not int or challenge <= stable))):
        return None
    v1 = plain(chart.evidence['prediction']['V1'])
    evidence = v1.get('evidence') or {}
    scope = evidence.get('scope', {})
    if (v1.get('referenceRollSpeedIPS') != 20 or evidence.get('estimate', {}).get('currentBestScore') != chart.current_pb
            or any(scope.get(k) != action.evidence.b4['action'].get(k) for k in (
                'profile','region','canonicalChartId','catalogRevision','portfolioRevision','scoreRevision','sourceHash'))):
        return None
    now = datetime.fromisoformat(snapshot.as_of)
    row = chart.evidence['row']
    current = dict(currentPB=chart.current_pb, prediction=v1)

    def verify(target, kind):
        if type(row.get('scoreCeiling')) is not int or not chart.current_pb < target <= row['scoreCeiling']:
            return None
        check = target_action(current, target, kind, now)
        if check and check['actionability']['readiness'] in ('ready_now','reasonable_stretch'):
            return check
        return None

    verified = verify(stable, 'stable')
    optional = verify(challenge, 'pb_challenge') if challenge is not None else None
    if not verified or (challenge is not None and not optional):
        return None
    # Refresh the explanation, cohort position, readiness and source hash as a unit.
    # Only the historical numeric goals cross the catalog revision.
    cohort = cohort_summary(row['cohort'], chart.current_pb, stable, challenge)
    decision = dict(chart.evidence['decision'], cohort=cohort)
    current_chart = replace(chart, evidence=dict(chart.evidence, decision=decision))
    ranking = dict(song_id=row['song_id'], sourceModel='Owner-reviewed target / current V1 B4')
    return pb._recommend(current_chart, ranking, verified, optional)


def _restore_family_representatives(snapshot, old, charts, candidates):
    """Apply the original PB admission to a reviewed chart displaced by a sibling.

    R2.0 PB rank keeps only one course per song family. Test the archived course
    with the same frozen chart evidence before replacing that representative.
    """
    ordered = list(candidates)
    represented = {charts[a.chart_id].family:i for i,a in enumerate(ordered) if a.module == 'pb'}
    for (module, cid), goal in old.items():
        chart = charts.get(cid)
        if module != 'pb' or chart is None or chart.family not in represented:
            continue
        index = represented[chart.family]
        selected = ordered[index]
        if (module, selected.chart_id) in old:
            continue
        admitted = pb.generate(replace(snapshot, charts=(chart,))).candidates
        if not admitted or not _current_scope(snapshot, chart, goal, admitted[0]):
            continue
        retained = _retained_pb(snapshot, chart, goal, admitted[0])
        if retained:
            ordered[index] = retained
    return tuple(ordered)


def protect(snapshot, player, archive, candidates):
    """Use the archive verified by the private input producer, on cold generations only.

    Archive files and the R2.0 action model stay immutable. Only currently
    admitted candidates qualify, so a held, completed or withdrawn chart cannot
    re-enter via its old approval. Keep the current ranking and FLAG fit.
    """
    if not archive or (archive['principal'], archive['publication'], archive['fingerprint']) != (
            player, snapshot.publication, snapshot.fingerprint):
        return tuple(candidates)
    old = {}
    for card in archive['cards']:
        for goal in card['goals']:
            if goal['module'] in ('pb', 'flag'):
                key = goal['module'], card['chart_id']
                if key in old or card['chart_id'] != goal['chart_id']:
                    raise ValueError('ambiguous archived score target')
                old[key] = goal
    charts = {c.chart_id:c for c in snapshot.charts}
    result = []
    for action in candidates:
        original = old.get((action.module, action.chart_id))
        if original:
            chart = charts[action.chart_id]
            if not _current_scope(snapshot, chart, original, action):
                continue
            if action.module == 'pb':
                action = _retained_pb(snapshot, chart, original, action)
                if action is None:
                    continue
            elif (action.target != original['target'] or plain(action.lifecycle) != original['lifecycle']
                  or action.evidence.details['scoreline'] != original['target']
                  or action.evidence.details['targetRank'] != original['lifecycle']['threshold']):
                continue
        result.append(action)
    return _restore_family_representatives(snapshot, old, charts, result)
