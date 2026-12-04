"""Preferences and archived legacy schema; no weekly mission writer."""
import json

from .adaptive import CONFIG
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
