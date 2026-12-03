"""Post-candidate experiments. Core output and formal goal definitions are immutable."""
from collections import Counter
from copy import deepcopy
from .cohort import RATING_DEFINITION, SCORE_DEFINITION


def run_models(rows, *, artifact=None, rating_position=None, catalog_revision='',
               rating_definition=RATING_DEFINITION, score_definition=SCORE_DEFINITION):
    baseline = deepcopy(list(rows))
    outputs = {name: deepcopy(baseline) for name in ('M0', 'M1', 'M2', 'M3')}
    if artifact is None:
        return outputs
    identities = [artifact.canonical(r.get('song_id'), r.get('level')) for r in baseline]
    counts = Counter(identities)
    evidence = {}
    for index, (row, identity) in enumerate(zip(baseline, identities)):
        if identity is None or counts[identity] != 1:
            continue
        match = artifact.lookup(identity, rating_definition, rating_position,
                                catalog_revision=catalog_revision, score_definition=score_definition)
        if match is not None:
            evidence[index] = match
            for model in ('M1', 'M2', 'M3'):
                outputs[model][index]['cohort'] = match.reference()
    # Evidence-only positions may move, and only within the existing strict/unplayed/goal group.
    # This is a lexicographic experiment, with no mixture of incompatible score scales.
    groups = {}
    for index in evidence:
        row = baseline[index]
        key = (row.get('is_in_strict_range'), row.get('is_unplayed'), row.get('target_key'))
        groups.setdefault(key, []).append(index)
    def priority(index):
        row, ref = baseline[index], evidence[index]
        target = row.get('target_score')
        if target is None or row.get('target_key') in ('full_combo', 'dondaful'):
            return (1, index)
        # Typical band first; above-band is a stretch reference, never a claim of inability.
        return (0 if ref.q25 <= target <= ref.q75 else 1, index)
    for indices in groups.values():
        ordered = [outputs['M2'][i] for i in sorted(indices, key=priority)]
        for index, row in zip(indices, ordered):
            outputs['M2'][index] = row
    for index, ref in evidence.items():
        row = outputs['M3'][index]
        target, pb = row.get('target_score'), row.get('score')
        if (target is not None and pb is not None and target > pb
                and row.get('target_key') not in ('full_combo', 'dondaful')):
            # Suggest a reversible practice step only when the formal goal exceeds the IQR.
            step = min(target, int(ref.q75))
            if target > ref.q75 and pb < step < target:
                row['practice_target_score'] = step
                row['practice_gap'] = step - pb
    return outputs
