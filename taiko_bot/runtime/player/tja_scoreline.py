"""Estimate a single unbranched chart's points without changing the catalog."""

from dataclasses import dataclass
from fractions import Fraction
from math import ceil

from sakura_taiko_core.parser.tja import _build_measures, _Command, _NoteChunk, _split_courses
from sakura_taiko_core.score.scoreline import _score_target_map
from taiko_bot.offline.catalog_chart_policy import single_profiles


_RATES = {1: 6, 2: Fraction(15, 2), 3: 10, 4: 15, 5: 15}


@dataclass(frozen=True)
class Timing:
    rolls: list[Fraction]
    scoring_seconds: Fraction
    balloon_hits: list[int]


def _periods(bpm: str) -> tuple[Fraction, Fraction]:
    value = Fraction(bpm)
    if value <= 0:
        raise ValueError("Invalid BPM")
    period = 60 / value
    # Quantize each beat half-up, before subdivision or accumulation.
    micros = (period * 1_000_000 + Fraction(1, 2)) // 1
    return period, Fraction(micros, 1_000_000)


def _events(lines, bpm):
    """Yield symbol, playable seconds and scoring seconds for each slot or delay."""
    period, tick = _periods(bpm)
    beats = Fraction(4)
    for measure in _build_measures(lines):
        slots = sum(len(c.text) for c in measure.components if isinstance(c, _NoteChunk))
        position = 0
        for part in measure.components:
            if isinstance(part, _Command):
                if part.name == 'MEASURE':
                    beats = 4 * Fraction(part.arg.replace(' ', ''))
                    if beats <= 0 or position:
                        raise ValueError("Invalid measure")
                elif part.name == 'BPMCHANGE':
                    period, tick = _periods(part.arg)
                elif part.name == 'DELAY':
                    delay = Fraction(part.arg)
                    if delay < 0:
                        raise ValueError("Negative delay")
                    yield '0', delay, delay
                continue

            step = beats / slots
            duration, scored = step * period, step * tick
            for symbol in part.text:
                if symbol == '8':
                    # Only the score budget gets an extra slot, capped at a 48th note.
                    on_grid = (4 * position * step).denominator == 1
                    tail = 0 if on_grid else min(step, Fraction(1, 12)) * tick
                    yield symbol, 0, tail
                else:
                    yield symbol, duration, scored
                position += 1
        if not slots:
            yield '0', beats * period, beats * tick


def _timing(lines, balloons, bpm) -> Timing:
    scoring = elapsed = Fraction(0)
    rolls, hits = [], []
    active = None
    for symbol, duration, scored in _events(lines, bpm):
        if symbol in '567' and not active:
            active = symbol
            elapsed = Fraction(0)
        elif symbol == '8' and active:
            if active == '7':
                if len(hits) >= len(balloons):
                    raise ValueError("Missing balloon count")
                required = balloons[len(hits)]
                if not 0 < required <= 60 * elapsed:
                    raise ValueError("Unbreakable balloon")
                hits.append(required)
            else:
                rolls.append(elapsed)
                scoring += scored
            active = None
        elif symbol not in '01234' and symbol != active:
            raise ValueError("Unsupported long note")
        elif active and symbol in '1234':
            raise ValueError("Overlapping notes")
        if active:
            elapsed += duration
            if active in '56':
                scoring += scored
    if active or len(hits) != len(balloons):
        raise ValueError("Incomplete long note data")
    return Timing(rolls, scoring, hits)


def predict_scoreline(text: str, level: int) -> dict:
    profile = single_profiles(text).get(level)
    if not profile or profile['branch'] != 'unbranched' or profile['notes'] <= 0:
        raise ValueError("No eligible single chart")
    lines = profile['text'].splitlines()
    block, = _split_courses(lines)
    timing = _timing(block.chart_lines, block.balloons, lines[0].removeprefix('BPM:'))

    # Both rounding steps apply once to the whole chart.
    base = (_RATES[level] * timing.scoring_seconds) // 1
    roll_budget = (9 * base + 7) // 8
    count = profile['notes']
    bonus = 100 * (sum(timing.balloon_hits) + roll_budget)
    points = 10 * ceil(Fraction(1_000_000 - bonus, 10 * count))
    if points <= 0:
        raise ValueError("Invalid estimated points")
    goku = count * points + bonus
    return dict(
        level=level, max_combo=count, initial_points=points, ok_points=points // 20 * 10,
        goku_score=goku, rating_scores=_score_target_map(goku),
        roll_times=list(map(float, timing.rolls)), roll_total_seconds=float(sum(timing.rolls)),
        balloons=timing.balloon_hits, balloon_hits=sum(timing.balloon_hits),
    )
