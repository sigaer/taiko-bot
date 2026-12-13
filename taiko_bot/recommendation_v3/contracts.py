"""Versioned private recommendation evidence. Provenance is inherited by field group."""
from math import isclose

from sakura_taiko_core import __version__ as CORE
from sakura_taiko_core.rating.v2 import V2_DIM_COLUMNS
from taiko_bot.recommendation_pilot.v2_prediction_r18 import digest
from .artifacts import require
from .catalog import PROFILE
from .personal import VERSION

SCHEMA = 'recommendation-evidence/3'
POLICY = 'v3-shadow/1'


def bind(rows, cat, records, history, feedback, models, at):
    evidence = dict(version=SCHEMA, asOf=at, snapshot=digest(records), historyHash=digest(history),
                    feedbackHash=digest(feedback or {}), catalog=cat.revision, sources=cat.hashes,
                    models=models.hashes, trainedBefore=models.cutoff, referenceFold=models.reference_fold,
                    rating=PROFILE, core=CORE, policy=POLICY, source='wahlap',
                    provenance=dict(
                        currentScore=['snapshot', 'native PB', 'observed'],
                        chart=['catalog', 'chart.revision', 'chart.tjaComplete'],
                        prediction=['snapshot+historyHash+catalog', VERSION, 'prediction.confidence'],
                        cohort=['models.group', 'v3-model/1', 'cohort.ci'],
                        probability=['models.calibration', 'v3-model/1', 'targets.support'],
                        scenario=['catalog+snapshot', 'judgement/1', 'conditional on rolls'],
                        rating=['scenario+catalog+snapshot', PROFILE, 'deterministic given scenario']))
    for row in rows:
        require(set(row['prediction']['demand']) == set(V2_DIM_COLUMNS))
        require(row['prediction']['version'] == VERSION)
        require(row['main'] in row['targets'] and row['main']['rating']['gain'] > 0)
        for goal in row['targets']:
            score = goal['score']
            require(score == goal['scenario']['score'] and score > (row['currentScore'] or 0))
            require((goal['probability'] is None) == (goal['support'] is None))
            rating = goal['rating']
            require(isclose(rating['gain'], rating['targetRating'] - rating['currentRating'], abs_tol=1e-10))
        row['evidenceId'] = digest([evidence, row])
    return evidence
