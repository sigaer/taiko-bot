"""Additive planning state. The original ledger remains readable by the rollback release."""
import json

from .adaptive import CONFIG, level
from .ledger import activity, encode

DDL = (
    """CREATE TABLE practice_preferences (
       player TEXT PRIMARY KEY REFERENCES player, practice_focus TEXT NOT NULL DEFAULT '均衡',
       challenge_intensity TEXT NOT NULL DEFAULT '均衡', preference_updated_at INTEGER NOT NULL)""",
    """CREATE TABLE plan_generation (
       id INTEGER PRIMARY KEY, player TEXT NOT NULL, week INTEGER NOT NULL, at INTEGER NOT NULL,
       version TEXT NOT NULL, input_digest TEXT NOT NULL, snapshot TEXT NOT NULL,
       adaptive_profile_snapshot TEXT NOT NULL, FOREIGN KEY(player,week) REFERENCES cycle)""",
    'CREATE INDEX plan_week ON plan_generation(player,week,id)',
    """CREATE TABLE mission_replacement_history (
       old_id INTEGER PRIMARY KEY REFERENCES mission, new_id INTEGER UNIQUE REFERENCES mission,
       player TEXT NOT NULL, week INTEGER NOT NULL, at INTEGER NOT NULL,
       FOREIGN KEY(player,week,old_id) REFERENCES mission(player,week,id),
       FOREIGN KEY(player,week,new_id) REFERENCES mission(player,week,id))""",
)


def migrate_plan(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='plan_generation'").fetchone():
        for statement in DDL:
            conn.execute(statement)


def settings(conn, player):
    row = conn.execute('SELECT practice_focus,challenge_intensity FROM practice_preferences WHERE player=?',
                       (player,)).fetchone()
    return tuple(row) if row else ('均衡', '均衡')


def set_preference(conn, player, week, verb, choice, now):
    focus, intensity = settings(conn, player)
    options = CONFIG['focus' if verb == 'focus' else 'intensities']
    if choice not in options:
        raise ValueError('unknown practice preference')
    updated = (choice, intensity) if verb == 'focus' else (focus, choice)
    if updated != (focus, intensity):
        conn.execute('INSERT INTO practice_preferences VALUES(?,?,?,?) ON CONFLICT(player) DO UPDATE SET '
                     'practice_focus=excluded.practice_focus,challenge_intensity=excluded.challenge_intensity,'
                     'preference_updated_at=excluded.preference_updated_at', (player, *updated, now))
        activity(conn, player, week, 'PreferencesUpdated', now, verb, encode(updated))


def history(conn, player, week):
    # Skip empty cycles. Abandonment is relevant to repetition, never ability.
    # Every practice now starts when issued, so a start no longer shows intent:
    # the player tried one by keeping it, or by a verified play of its chart.
    tried = '''(EXISTS (SELECT 1 FROM activity a WHERE a.player=m.player AND a.mission_id=m.id
        AND a.kind='MissionAccepted') OR EXISTS (SELECT 1 FROM evidence_event e
        WHERE e.player=m.player AND e.mission_id=m.id AND e.grade IN ('A','B')))'''
    engaged = f'''({tried} OR status='abandoned' OR EXISTS (
        SELECT 1 FROM activity a WHERE a.player=m.player AND a.mission_id=m.id AND a.kind='MissionAbandoned'))'''
    rows = conn.execute(f"""SELECT week,spec,status,{tried} AS tried,EXISTS(
        SELECT 1 FROM evidence_event e WHERE e.player=m.player AND e.mission_id=m.id AND achieved=1 AND grade IN ('A','B')
        ) AS verified,EXISTS(SELECT 1 FROM activity a WHERE a.player=m.player AND a.mission_id=m.id
        AND a.kind='MissionContinued') AS continued FROM mission m WHERE player=? AND week IN (
        SELECT DISTINCT week FROM mission m WHERE player=? AND week<? AND {engaged} ORDER BY week DESC LIMIT ?
        ) AND {engaged} ORDER BY week,id""",
        (player, player, week, CONFIG['history_weeks']))
    attempts = wins = 0
    recent, weeks = [], set()
    for row in rows:
        spec = json.loads(row['spec'])
        weeks.add(row['week'])
        recent.append((spec['chart'], spec['category']))
        if row['status'] == 'completed':
            recent.append(recent[-1])
        # A challenge carried into the next week is still being tried there.
        if (row['tried'] and (row['status'] == 'completed' or not row['continued'])
                and row['status'] in ('completed', 'accepted', 'expired') and level(spec) == 'stretch'):
            attempts += 1
            wins += int(row['status'] == 'completed' and row['verified'])
    boost = wins >= CONFIG['adaptive_min_completed'] and wins * 100 >= CONFIG['adaptive_percent'] * attempts
    return dict(weeks=sorted(weeks), accepted_challenges=attempts, verified_challenges=wins, boost=boost,
                recent=recent)


def exchanges(conn, player, week):
    return list(conn.execute('SELECT old_id,new_id FROM mission_replacement_history WHERE player=? AND week=?',
                             (player, week)))
