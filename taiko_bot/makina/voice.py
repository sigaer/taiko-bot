"""Prewritten responses. One verifiable context and one short reaction per delivery.

    line = voice.choose(scene, facts, bond, now, history.copies)
    text = line.say(facts)

The lines live in voice_book/. A line is offered only when every fact it needs is
present, so pass what is proven and leave the rest out. Numbers arrive formatted
(f'{n:,}'), names already through safe_name. A name too long for a line simply
moves the choice to another line.

Facts by scene. (x) must be there for the scene to have a line at all. Every other
scene also has lines without any fact.

  home, one moment
    hello, ordinary, spring, summer, autumn, winter,
    time_morning, time_noon, time_evening, time_night      name
    legacy            (charts)
    festival          (festival) and the key of that day, both from festival(now)
    return            (days) old_target, name
    before_session    gap + line, title. Of the goal shown first
    near              (gap, line)
    attempts          (gap) with (before) and/or (steps). One frozen goal, two verified gaps
    not_yet           (play) with gap + line, or target when the goal has no score gap
    practice          (play) self_chosen, title: an observed play on a chart the player chose
    habit             charts: distinct charts this week, 3 or more
                      direction: a focus the player chose
                      title + weeks or practised + weeks: from habits.read. Bond 3+
    pb, tiny_pb, big_pb  (delta). pb_scene(before, delta) picks the scene
    crown (combo)  perfect (perfect)  clear (clear)  debut (debut)  gold (gold)  goal (goal)
    self_chosen, title may also accompany a verified PB, clear, full combo or all-good result.
    long              (days), a lower bound. gold: this result is also a gold
    trio (trio)  levels (levels)  last_gold (two_golds)  last_level (missing)  full (full)
    bond              (level)
    level_up          (level) milestone: a level with a story, top: the last level
    anniversary       (years) since the earliest confirmed record. from_record: it predates the first visit
    recall            (memory) title, when: '2026 年 10 月', only with a trusted date
  chat                chat, warm (target), rest, empty_memory
  personal cards
    memory_card       the kind and tags of the card (first, long, perfect, combo, reunion, gold, goal,
                      approach, debut, clear, day), days, steps, months, delta, gap, weeks, together_days,
                      years, journey (first record to full combo), today (same date in an earlier year)
    compare           charts, before + after with their units, title, delta, flat
  letters, up to 60 characters
    week_letter_open  charts (2 or more), single, quiet, title, golds, goals, combo, revised
    week_letter_close next_title, gap
    month_open        charts, title: most recorded, crowns, quiet, sparse
    month_close       steady
    season_open       chapter: its name, charts. The running chapter
    season_close      chapter, weeks: weeks with records, quiet
    anniversary_letter  years, charts, title: earliest confirmed chart, partial: the start is missing, sparse
    checklist_empty   none
    checklist_done    (done): songs with a new result, all: every one of them
  shop
    shop_browse       none
    shop_bought       item, partial_set
    equipped          item, and one of outfit, background, frame, expression, palette. On its own: removed
    collection_goal   item, gap, weeks, ready. Without a goal: unset (then nothing else)
  nickname (name) after it was saved, bond 3+. nickname_off after it was reset

Longer texts are in story_book.
"""
from hashlib import sha256
import re

from .voice_book import BOOK, DAY, FALLBACK, Line
from .voice_book.almanac import festival, season_scene, time_scene

INDEX = {line.id: line for line in BOOK}
SCENES = {}
for _line in BOOK:
    SCENES.setdefault(_line.scene, []).append(_line)

# How many confirmed copies visits.history hands to `choose`. A shorter window
# forgets a line before the larger scenes have gone round once, and would take
# a scene missing from it for a new one.
WINDOW = 96
# These facts describe the whole situation: a quiet week, an item just put away,
# a card without a song. A line that ignores them would be out of place.
DECISIVE = frozenset(('quiet', 'single', 'removed', 'unset', 'ready', 'top', 'partial_set', 'flat', 'day', 'all'))

# A claim that singles out one card. Said a second time in the same album it would no longer be true.
ONCE = frozenset(('r22.memory_card.take_along',))


def pb_scene(before, delta):
    """How big an improvement feels, measured against the points still open on the chart.

    No judgement counts are inferred from a score difference. A leap closes at least a quarter
    of the distance to 1,000,000 and is 10,000 or more, so
    960,000 to 970,000 counts and 500,000 to 530,000 does not. Close to the top even 1,000 points can
    be a tenth of what is left and is no longer tiny.
    """
    left = 1_000_000 - before
    if before and delta >= 10_000 and delta * 4 >= left:
        return 'big_pb'
    return 'tiny_pb' if delta <= 2_000 and delta * 10 < left else 'pb'


def shape(text):
    """The parts of a sentence a returning player hears first: how it opens and how it ends."""
    text = re.sub(r'\{\w+\}', '#', text)
    opening = re.split('[，。！？、]', text, maxsplit=1)[0]
    ending = text.rstrip('」')[-1:]
    if ending == '。':
        ending = '吧' if text.endswith('吧。') else ''
    return opening if len(opening) <= 6 else '', ending


def _alike(a, b):
    return any(x and x == y for x, y in zip(shape(a), shape(b)))


def _draw(line, bond, base, now):
    """A repeatable daily shuffle, smaller first. Personal and current-stage lines come up sooner, not always."""
    weight = (1 + len(line.required) - base) * (2 if line.minimum > 1 and bond - line.minimum <= 2 else 1)
    seed = sha256(f'{now // DAY}/{line.id}'.encode()).digest()
    return 1 - (int.from_bytes(seed[:6], 'big') / 2 ** 48) ** (1 / weight)


def options(scene, facts, bond):
    """Every line that may be said now, in book order. For pages that keep one line instead of rotating."""
    found = [line for line in SCENES.get(scene, ()) if line.minimum <= bond <= line.maximum and line.render(facts)]
    return [line for line in found if DECISIVE.intersection(line.required)] or found


def choose(scene, facts, bond, now, shown, only=()):
    """Avoid recent confirmed copies and the previous sentence shape, then go round the scene.

    `shown` is (copy id, time), newest first. `only` narrows the lines to these ids.
    """
    found = [line for line in options(scene, facts, bond) if not only or line.id in only]
    if not found:
        return choose('ordinary', {}, 1, now, shown) if scene != 'ordinary' else SCENES['ordinary'][0]
    if not shown:
        if scene == 'hello':  # heard once in a lifetime, so the day decides which one
            return min(found, key=lambda line: _draw(line, bond, 0, now))
        # Any other first delivery is the same for everyone at this stage.
        return max(found, key=lambda line: line.minimum)
    previous = next((INDEX[key].text for key, _ in shown if key in INDEX), '')
    if len(shown) < WINDOW and not any(INDEX[key].scene == scene for key, _ in shown if key in INDEX):
        # Her first time in this scene, as far as a complete history can tell: the opener written for it.
        return max(found, key=lambda line: (not _alike(line.text, previous), len(line.required)))
    history = {key: (stamp, i) for i, (key, stamp) in reversed(tuple(enumerate(shown)))}
    base = min(len(line.required) for line in found)

    def rank(line):
        stamp, age = history.get(line.id, (0, len(shown)))
        return int(now - stamp < line.cooldown), int(_alike(line.text, previous)), -age, _draw(line, bond, base, now)
    return min(found, key=rank)


def page_line(conn, player, state, now, scene, **facts):
    """An optional reaction for an action. Keep its id on the normal delivery receipt, never the name."""
    from . import visits
    line = choose(scene, facts, state['profile']['bond_level'], now, visits.history(conn, player, now).copies)
    if line.scene != scene:
        return ''
    state.setdefault('visit_trace', {})['copy_id'] = line.id
    return line.render(facts)
