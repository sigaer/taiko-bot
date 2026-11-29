"""Private, bounded pilot feedback; no ability updates and no score-store writes."""
import json
from pathlib import Path
import secrets
import sqlite3
import time

CHOICES = {'想试试': 'interest', '目标太高': 'target', '目标太低': 'target',
           '不喜欢歌曲': 'preference', '暂时不想练': 'readiness'}


class FeedbackStore:
    def __init__(self, directory):
        directory = Path(directory)
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = directory / 'feedback.sqlite3'
        # Restrict the file before SQLite opens it. Directory is admin configuration, never user text.
        self.path.touch(mode=0o600, exist_ok=True)
        self.path.chmod(0o600)
        with self._connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, actor TEXT, principal TEXT, expires REAL, payload TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS events (token TEXT, item INTEGER, category TEXT, choice TEXT, created REAL, context TEXT, PRIMARY KEY(token,item,category))')

    def _connect(self):
        return sqlite3.connect(self.path, timeout=2)

    def create(self, actor, principal, rows, *, model, mode, revision, now=None, experiment_version='bot-r0-r1'):
        now = time.time() if now is None else now
        token = secrets.token_hex(8)
        # Deliberately exclude player name, user ID, PB and raw records from retained event context.
        items = [dict(songId=r['song_id'], level=r['level'], target=r.get('target_key'),
                      targetScore=r.get('target_score'), practiceTarget=r.get('practice_target_score'),
                      model=model, mode=mode, catalogRevision=revision, experimentVersion=experiment_version,
                      targetTiers=r.get('targetTiers'),
                      suggestedTarget=r.get('suggestedTargetScore'), targetHash=r.get('action', {}).get('targetHash'),
                      effectiveModel=model if model == 'M0' or 'cohort' in r else 'M0',
                      snapshotRevision=r.get('cohort', {}).get('snapshotRevision'),
                      cohortModelVersion=r.get('cohort', {}).get('modelVersion')) for r in rows[:20]]
        with self._connect() as db:
            db.execute('DELETE FROM sessions WHERE expires <= ?', (now,))
            db.execute('DELETE FROM events WHERE created < ?', (now - 90 * 86400,))
            # Bound stored contexts even if callers flood the pilot.
            db.execute('DELETE FROM sessions WHERE token IN (SELECT token FROM sessions ORDER BY expires DESC LIMIT -1 OFFSET 999)')
            db.execute('INSERT INTO sessions VALUES (?,?,?,?,?)',
                       (token, str(actor), str(principal), now + 1800, json.dumps(items)))
        return token

    def record(self, actor, principal, token, index, choice, *, now=None):
        if choice not in CHOICES or type(index) is not int:
            raise ValueError('反馈选项或序号无效')
        now = time.time() if now is None else now
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            session = db.execute('SELECT actor,principal,expires,payload FROM sessions WHERE token=?', (token,)).fetchone()
            if not session or session[0:2] != (str(actor), str(principal)) or session[2] <= now:
                raise ValueError('推荐会话已失效或不属于当前账号，请重新获取推荐')
            items = json.loads(session[3])
            if not 1 <= index <= len(items):
                raise ValueError('推荐序号无效')
            db.execute('INSERT INTO events VALUES (?,?,?,?,?,?) ON CONFLICT(token,item,category) DO UPDATE SET choice=excluded.choice,created=excluded.created',
                       (token, index, CHOICES[choice], choice, now, json.dumps(items[index - 1])))
            db.execute('DELETE FROM events WHERE rowid IN (SELECT rowid FROM events ORDER BY created DESC LIMIT -1 OFFSET 10000)')
        return f'已记录“{choice}”（{ {"interest":"兴趣","target":"目标","preference":"歌曲偏好","readiness":"练习意愿"}[CHOICES[choice]] }），不会据此修改六维能力。'
