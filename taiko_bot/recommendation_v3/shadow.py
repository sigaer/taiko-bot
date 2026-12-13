"""Both arms consume this exact snapshot. No state changes or implicit promotion."""
from taiko_bot.overall_rating_recommendation import recommend as v2
from .contracts import bind
from .catalog import PROFILE
from .ranking import optimize
from .targets import Session


def compare(cat, records, models, at, *, history=(), limit=20, feedback=None, observe=None):
    if at < models.cutoff:
        raise ValueError('future model')
    reference = v2(records, cat.songs, cat.available, cat.defaults, PROFILE, cat.refs, limit)
    session = Session(cat, records, models, history)
    if reference.current_rating != session.rating.baseline:
        raise ValueError('baseline mismatch')
    pool = [row for family in session.keys if (row := session.candidate(family))]
    candidate = optimize(session, pool, limit, feedback or {})
    if observe:
        observe(session, pool, reference.rows, candidate)
    evidence = bind(candidate, cat, records, history, feedback, models, at)
    return dict(evidence=evidence, v2=reference.rows, candidate=candidate, currentRating=reference.current_rating,
                diagnostic=dict(eligible=len(pool), matched=sum(r['cohort'] is not None for r in pool),
                                adjusted=sum(bool(r['prediction']['cohortAdjustment']) for r in pool)))
