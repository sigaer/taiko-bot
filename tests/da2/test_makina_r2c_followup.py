"""Execute the aggregate reports against disposable, run-scoped business records."""
import os
from pathlib import Path
import subprocess
from uuid import uuid4

import pytest
from test_growth_postgres import db  # noqa: F401

pytestmark = pytest.mark.usefixtures("score_contracts", "empty_score_database")
WEEK = 7 * 86400
OPS = Path(__file__).resolve().parents[2] / "maintenance/da2"


def review(conn, batch, monday, report='growth_followup'):
    # Same SQL, with psql literals quoted by psycopg. Use an explicitly
    # read-only transaction. The release rehearsal also uses the psql CLI.
    query = (OPS / f'{report}.sql').read_text()
    body = [s.strip() for s in query.split(';') if s.strip()]
    assert body[0].endswith('BEGIN READ ONLY') and body[-1] == 'COMMIT'
    if report == 'growth_status':
        # Check psql's single-row guard against the very same private database.
        info = conn.info
        result = subprocess.run(
            [Path(os.getenv('DA2_PG_BIN', '')) / 'psql', '-XqAtw', '-h', info.host, '-p', str(info.port),
             '-U', info.user, '-d', info.dbname, '-v', 'run=' + batch, '-v', f'week={monday}', '-f', '-'],
            input=query, capture_output=True, text=True, timeout=20, check=True)
        return [tuple(int(v) if v.isdigit() else v for v in row.split('|')) for row in result.stdout.splitlines()]
    with conn, conn.cursor() as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
        plain = lambda value: cursor.mogrify('%s', (str(value),)).decode()
        result = []
        for line in body[1:-1]:
            cursor.execute(line.replace(":'run'", plain(batch)).replace(":'week'", plain(monday)))
            if cursor.description:
                result.extend(cursor.fetchall())
        return result


def test_followup_counts_confirmed_return_not_recency_or_exp(db):
    from da2.runtime import activate
    from taiko_bot.makina.reward_weeks import week_start
    conn, batch = db
    other = str(uuid4())
    activate(conn, "growth", other)
    with conn, conn.cursor() as cur:
        cur.execute("SELECT floor(extract(epoch FROM now()))::bigint")
        this_week = week_start(cur.fetchone()[0])
        week = this_week - 9 * WEEK
        for run, name in ((batch, 'one'), (batch, 'two'), (batch, 'absent'), (other, 'other')):
            cur.execute("INSERT INTO growth.player VALUES (%s,%s,'{}','{}',%s)", (name, week - 1, run))

        def visit(name, index, key, kind='visit', run=batch):
            cur.execute("""INSERT INTO growth.makina_visit
                        (player,request_key,delivered_at,kind,page,run_id) VALUES (%s,%s,%s,%s,'主页',%s)""",
                        (name, key, week + index * WEEK, kind, run))

        def play(name, index, key, kind='play'):
            when = week + index * WEEK if index is not None else None
            cur.execute("""INSERT INTO growth.practice_event
                        (player,chart,kind,event_key,publication,grade,reward_week,spec,detail,observed_at,run_id)
                        VALUES (%s,'song:1:course:4',%s,%s,'p','A',%s,'{}','{}',%s,%s) RETURNING id""",
                        (name, kind, key, when, this_week, batch))
            return cur.fetchone()[0]

        visit('one', 0, 'opening')
        visit('one', 0, 'repeat')
        visit('one', 1, 'again')
        visit('one', 4, 'passive', 'held_sheet')
        visit('two', 0, 'unknown', 'unidentified')
        visit('two', 0, '')
        visit('absent', 4, 'not-in-cohort')
        visit('one', 8, 'last-ended')
        visit('one', 9, 'ongoing')
        visit('other', 0, 'foreign', run=other)
        play('one', 0, 'initial')
        play('two', 0, 'initial')
        play('two', 0, 'repeat')
        play('two', 4, 'returned')
        play('two', None, 'undated')
        prior = play('one', 1, 'disproved')
        play('one', None, f'revision/{prior}', 'correction')
        play('absent', 1, 'different-player')
        play('absent', None, 'no-week')
        cur.execute("""INSERT INTO growth.makina_setting
                    VALUES ('one','visit.retry.example','[]',%s,%s)""", (week, batch))
        cur.execute("""INSERT INTO growth.practice_evidence_gap
                    VALUES ('two','c','p',2,%s,'{}',%s)""", (week, batch))

    assert review(conn, batch, week) == [('delivered', 1, 1, 0), ('practiced', 2, 0, 1)]
    assert review(conn, other, week) == [('delivered', 1, 0, 0)]
    assert review(conn, batch, this_week - WEEK) == [('delivered', 1, None, None)]
    assert review(conn, batch, this_week) == []
    assert review(conn, batch, week + 1) == []
    assert review(conn, batch, week, 'growth_status')[-4:] == [(1, week), (1,), (0,), (0,)]


def test_status_requires_existing_runtime_and_shanghai_monday(db):
    from datetime import datetime
    from taiko_bot.makina.release_calendar import ANCHOR
    from taiko_bot.makina.reward_weeks import SHANGHAI

    conn, batch = db
    rows = review(conn, batch, ANCHOR, 'growth_status')
    assert rows[1] == (datetime.fromtimestamp(ANCHOR, SHANGHAI).date().isoformat(),)
    for run, week in ((batch, ANCHOR + 1), (batch, ANCHOR + 8 * 3600),
                      (batch, ANCHOR * 1000), (str(uuid4()), ANCHOR)):
        with pytest.raises(subprocess.CalledProcessError) as error:
            review(conn, run, week, 'growth_status')
        assert error.value.returncode == 3 and not error.value.stdout.strip()


def test_status_checks_weekly_extras_separately_from_base_and_goals(db):
    from taiko_bot.makina.goal_catalog import TABLES
    from taiko_bot.makina.release_calendar import ANCHOR
    conn, batch = db
    extras = TABLES[0]['extras']
    assert sum(amount for *_, amount in extras) == 35
    with conn, conn.cursor() as cur:
        def reward(key, kind, exp, sand):
            cur.execute("""INSERT INTO growth.reward
                        (player,week,kind,entitlement,exp,sand,at,reason,reference,rule_version,normalization_version,run_id)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,'fixture','{}','1','1',%s)""",
                        (name, ANCHOR, kind, key, exp, sand, ANCHOR, batch))

        for name, more_exp, more_sand in (('limit', 0, 0), ('exp', 1, 0), ('sand', 0, 1)):
            cur.execute("INSERT INTO growth.player VALUES (%s,%s,'{}','{}',%s)", (name, ANCHOR, batch))
            cur.execute("""INSERT INTO growth.cycle
                        (player,week,end_at,grace_end,frozen_publication,rules,starting_crowns,original_cap,run_id)
                        VALUES (%s,%s,%s,%s,'p','{}','{}',100,%s)""",
                        (name, ANCHOR, ANCHOR + WEEK, ANCHOR + WEEK + 86400, batch))
            reward('base', 'PracticeReward', 100, 80)
            reward('goal', 'GoalReward', 100, 100)
            for key, _, _, amount in extras:
                reward(key, 'WeeklyExtra', amount, amount)
            if more_exp or more_sand:
                reward('extra', 'WeeklyExtra', more_exp, more_sand)
    assert review(conn, batch, ANCHOR, 'growth_status')[-1] == (2,)
    assert review(conn, batch, ANCHOR + WEEK, 'growth_status')[-1] == (0,)
