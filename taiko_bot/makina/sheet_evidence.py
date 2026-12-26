"""Project evidence after this sheet's delivery without inheriting old goal status."""
import json
from collections import defaultdict

from . import evidence, practice_revision
from .continuous_evidence import achievement, attendance, endpoint_attendance, change_proof


def attach(conn, grant, rows, now):
    if not rows:
        return
    by_chart = defaultdict(list)
    for row in rows:
        by_chart[row['spec']['chart']].append(row)
    marks = ','.join('?' for _ in by_chart)
    events = conn.execute(
        f"SELECT detail FROM practice_event e WHERE player=? AND chart IN ({marks}) "
        "AND kind='play' AND COALESCE(occurred_at,interval_start)>? AND " + practice_revision.current() + " ORDER BY id",
        (grant.player_id, *by_chart, min(row['started_at'] for row in rows)))
    for (raw,) in events:
        detail = json.loads(raw)
        previous, current = detail['previous_observation'], detail['current_observation']
        for row in by_chart[current['chart']]:
            baseline, start = row['baseline'], row['started_at']
            # Facts already present at delivery, or newer than this native
            # lease, cannot count as practice for this sheet.
            if not baseline['sequence'] < current['sequence'] <= grant.sequence:
                continue
            if not evidence._same_player(baseline, current):
                continue
            check = endpoint_attendance if detail.get('evidence') == 'durable_source_endpoints' else attendance
            play = check(previous, current, start, now)
            if play is None:
                continue
            row['facts'].add('play')
            if achievement(row['spec'], baseline, previous, current, start, play):
                row['verified'] = True
            if evidence.score_consistent(previous, current, since=start) and change_proof(previous, current, start, play):
                for module, field in (('pb', 'high_score'), ('flag', 'best_score_rank')):
                    before = previous['record'].get(field)
                    if type(before) is int and 0 < before < current['record'][field]:
                        row['facts'].add('growth-' + module)
            if current['sequence'] > row['observation']['sequence']:
                # A more recent score pair can contradict the PB time even
                # when the sheet's older delivery baseline looks plausible.
                row['observation'] = evidence.advance(previous, current)
    if grant.source != 'wahlap':
        return
    # A sync with no play leaves no event. Keep its score observation for
    # the case where the native history needed to replay this sheet has gone.
    for chart, raw in conn.execute(
            f"SELECT chart,observation FROM practice_observation WHERE player=? AND chart IN ({marks})",
            (grant.player_id, *by_chart)):
        checkpoint = json.loads(raw)
        for row in by_chart[chart]:
            prior = row['observation']
            if (prior['sequence'] <= checkpoint['sequence'] <= grant.sequence
                    and evidence._same_player(prior, checkpoint) and evidence._complete_counters(checkpoint)):
                row['score_checkpoint'] = checkpoint
