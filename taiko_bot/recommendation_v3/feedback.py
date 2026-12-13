"""Private pilot ledger. No writes to score stores, portfolio state or Viewer."""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import secrets
import sqlite3

from .facts import observations, outcome
from .catalog import token
from taiko_bot.recommendation_pilot.v2_prediction_r18 import digest

DAY = 86400
ACTIONS = {'ACCEPT', 'ADJUST', 'REJECT', 'ATTEMPT'}


class Ledger:
    def __init__(self, root, actor, principal):
        directory = Path(root) / 'recommendation-v3'
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = directory / 'events.sqlite3'
        self.path.touch(mode=0o600, exist_ok=True)
        self.subject = digest(str(principal))
        self.owner = digest([str(actor), str(principal)])
        with self.transaction() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS offers (
              session TEXT, item INTEGER, owner TEXT, issued INTEGER, payload TEXT,
              PRIMARY KEY (session,item));
            CREATE TABLE IF NOT EXISTS events (
              session TEXT, item INTEGER, kind TEXT, at INTEGER, body TEXT,
              PRIMARY KEY (session,item,kind),
              FOREIGN KEY (session,item) REFERENCES offers ON DELETE CASCADE);
            CREATE INDEX IF NOT EXISTS personal ON offers(owner,issued);
            """)

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN IMMEDIATE')
            yield db

    def offer(self, pair):
        session = secrets.token_hex(8)
        evidence = pair['evidence']
        at = evidence['asOf']
        with self.transaction() as db:
            db.execute('DELETE FROM offers WHERE issued < ?', (at - 90 * DAY,))
            for item, row in enumerate(pair['candidate'], 1):
                pred, goal = row['prediction'], row['main']
                payload = dict(subject=self.subject, family=row['family'], key=row['key'], evidenceId=row['evidenceId'],
                               evidence=evidence, mode=row['mode'], before=row['currentScore'],
                               stage=row['stageCount'], prediction=pred['predictedScore'],
                               p=goal['probability'], target=goal['score'], gain=goal['rating']['gain'])
                db.execute('INSERT INTO offers VALUES (?,?,?,?,?)',
                           (session, item, self.owner, at, json.dumps(payload)))
        return session

    def record(self, session, item, kind, at, adjusted=None):
        if kind not in ACTIONS or (kind == 'ADJUST') != (adjusted is not None):
            raise ValueError('invalid action')
        with self.transaction() as db:
            offer = db.execute('SELECT payload FROM offers WHERE session=? AND item=? AND owner=? '
                               'AND issued BETWEEN ? AND ?', (session, item, self.owner, at - 14 * DAY, at)).fetchone()
            if not offer:
                raise ValueError('unknown offer')
            if adjusted is not None and (type(adjusted) is not int or
                    not max(760000, (json.loads(offer[0])['before'] or 0) + 1) <= adjusted <= 2_000_000):
                raise ValueError('invalid adjusted target')
            if kind in ('ACCEPT', 'REJECT'):
                db.execute("DELETE FROM events WHERE session=? AND item=? AND kind IN ('ACCEPT','REJECT')",
                           (session, item))
            db.execute('INSERT OR REPLACE INTO events VALUES (?,?,?,?,?)',
                       (session, item, kind, at, json.dumps(dict(adjusted=adjusted))))

    def observe(self, cat, records, at):
        """Settle from independently verified, later account evidence, never user text."""
        now = {token(k): v for k, v in observations(records, cat).items()}
        with self.transaction() as db:
            query = """SELECT session,item,issued,payload FROM offers
                       WHERE owner=? AND issued BETWEEN ? AND ? AND NOT EXISTS
                       (SELECT 1 FROM events e WHERE e.session=offers.session
                        AND e.item=offers.item AND e.kind='RESULT') ORDER BY issued DESC"""
            for session, item, start, payload in db.execute(query, (self.owner, at - 14 * DAY, at - 1)):
                data = json.loads(payload)
                if data['evidence']['catalog'] != cat.revision:
                    continue
                row = now.get(data['family'])
                if not row or int(row['song_no']) != data['key'][0]:
                    continue
                old = dict(high_score=data['before'], stage_cnt=data['stage']) if data['stage'] else None
                actual = outcome(old, row, start, at)
                if actual is not None:
                    result = dict(actual=actual, stageAfter=int(row['stage_cnt']), error=actual - data['prediction'],
                                  hit=actual >= data['target'], delta=actual - (data['before'] or 0))
                    db.execute("INSERT OR IGNORE INTO events VALUES (?,?,'ATTEMPT',?,'{}')",
                               (session, item, at))
                    db.execute("INSERT INTO events VALUES (?,?,'RESULT',?,?)",
                               (session, item, at, json.dumps(result)))

    def preferences(self, at):
        result = {}
        with self.transaction() as db:
            sql = """SELECT payload,kind,body FROM offers LEFT JOIN events USING(session,item)
                     WHERE owner=? AND issued BETWEEN ? AND ? ORDER BY issued,events.at"""
            for payload, kind, body in db.execute(sql, (self.owner, at - 7 * DAY, at)):
                key = json.loads(payload)['family']
                pref = result.setdefault(key, dict(recent=1))
                if kind in ('ACCEPT', 'REJECT'):
                    pref['choice'] = kind
                if kind == 'ADJUST':
                    pref['adjusted'] = json.loads(body)['adjusted']
        return result

    def results(self):
        with self.transaction() as db:
            rows = db.execute("""SELECT payload,issued,at,body FROM offers JOIN events USING(session,item)
                                 WHERE owner=? AND kind='RESULT' ORDER BY at""", (self.owner,))
            return [dict(**json.loads(payload), issued=start, at=at, **json.loads(body))
                    for payload, start, at, body in rows]
