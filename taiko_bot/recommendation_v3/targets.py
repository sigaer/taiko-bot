"""Generate score scenarios before ranking. Use the same features in replay and inference."""
from taiko_bot.portfolio.crown import _count
from taiko_bot.recommendation_pilot.scoring_r18 import score_ceiling
from .catalog import PROFILE, token
from .facts import observations, clear_proof
from .personal import Personal
from .rating import Rating, scenario

FLOOR = 760000


def thresholds(prediction, ceiling):
    pb, center = prediction['currentScore'], prediction['predictedScore']
    if pb:
        extra = [pb + step for step in (2000, 5000, 10000, 20000, 30000)]
    else:
        extra = [center - 30000, center - 10000]
    points = {FLOOR, 800000, 850000, 900000, 950000, ceiling,
              center, center + 10000, center + 25000, *extra}
    return sorted(v for v in points if max(FLOOR, (pb or 0) + 1) <= v <= ceiling)


def position(group, score):
    if group is None:
        return None
    for q in (10, 25, 50, 75, 90):
        if score <= group[f'p{q}']:
            return f'≤P{q}'
    return '>P90'


class Session:
    def __init__(self, cat, records, models, history=()):
        self.cat, self.models = cat, models
        self.rating = Rating(records, cat.songs, cat.defaults, PROFILE, cat.refs)
        self.seen = observations(records, cat)
        self.player = Personal(self.rating.results, cat.songs, cat.defaults, PROFILE, cat.refs,
                               history, lines=cat.lines)
        self.keys = {}
        for key in sorted(cat.charts, key=lambda k: (cat.family(k) != k, k)):
            family = cat.family(key)
            self.keys.setdefault(family, key)

    def candidate(self, family):
        key = self.keys.get(family)
        prior = self.seen.get(family)
        if not key or (family in self.seen and prior is None):
            return None
        if prior and (_count(prior, 'high_score') < FLOOR and not clear_proof(prior)):
            return None
        if prior and (int(prior['song_no']), key[1]) != key:
            # Never transfer judgement counts across a different chart revision.
            actual = int(prior['song_no']), key[1]
            if actual not in self.cat.charts:
                return None
            key = actual
        group = self.models.match(family, self.rating.baseline, self.player.style)
        chart, line = self.cat.songs[key], self.cat.lines[key]
        pred = self.player.predict(key, line, prior, group)
        if not pred or (not prior and pred['predictedScore'] < FLOOR):
            return None
        if not self.cat.charts[key]['tjaComplete']:
            pred['confidence'] = 'low'
        mode = 'new' if not prior else 'mature' if _count(prior, 'stage_cnt') >= 4 else 'played'
        options = {}
        for threshold in thresholds(pred, score_ceiling(line)):
            play = scenario(chart, line, threshold, prior)
            if not play or play['score'] in options:
                continue
            score = play['score']
            margin = pred['predictedScore'] - score
            block = self.models.probability(mode, margin)
            options[score] = dict(score=score, margin=margin, scenario=play,
                                  probability=block['p'] if block else None, support=block,
                                  position=position(group, score), rating=self.rating.simulate(key, play))
        if not options:
            return None
        return dict(key=key, family=token(family), title=chart.title, mode=mode, chart=self.cat.charts[key],
                    pool=('new' if not prior else 'B20' if family in self.rating.top else
                          'outside' if any((r.song_id, r.level) == key for r in self.rating.results) else 'other'),
                    currentScore=pred['currentScore'], stageCount=_count(prior, 'stage_cnt') if prior else 0,
                    prediction=pred, cohort=group, targets=list(options.values()))
