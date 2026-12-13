"""Temporal, counter-confirmed target outcomes. Unknowns do not train the model."""
from taiko_bot.recommendation_v3.artifacts import Models, read_model
from taiko_bot.recommendation_v3.facts import observations, outcome
from taiko_bot.recommendation_v3.targets import Session


def windows(snapshots, cutoff):
    history = []
    for i, (start, before, reset) in enumerate(snapshots[:-1]):
        if reset:
            history.clear()
        end, after, restart = snapshots[i + 1]
        if not restart and end > max(start, cutoff) and end - start <= 14 * 86400:
            start = max(start, cutoff)
            yield start, end, before, after, history[-5:]
        history.append(before)


def calibration(cat, path, fold):
    data, fingerprint = read_model(path, cat.revision, 10**10)
    if data['referenceFold'] != fold:
        raise ValueError('reference fold mismatch')
    models = Models(data['cohorts'], {}, dict(group=fingerprint), data['cutoff'])

    def labels(cat, uid, series):
        output = []
        for start, end, before, after, history in windows(series, models.cutoff):
            previous, current = observations(before, cat), observations(after, cat)
            session = None
            for key, row in current.items():
                if key in previous and not previous[key]:
                    continue
                actual = outcome(previous.get(key), row, start, end)
                if actual is None:
                    continue
                if session is None:
                    session = Session(cat, before, models, history)
                candidate = session.candidate(key)
                if candidate:
                    for target in candidate['targets']:
                        output.append(dict(at=end, mode=candidate['mode'], account=uid,
                                           hit=actual >= target['score'], margin=target['margin']))
        return output
    labels.cohort_hash = fingerprint
    return labels
