"""Installed v1 rules stay immutable when R2 changes the wording."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from test_growth_postgres import db, world  # noqa: F401


# Byte-for-byte v1 package from main 7aa8c76a. This also works in a source
# archive without a .git directory. New policy versions need their own keys.
MAIN = {
    'achievements.v1.json': '32996d5ccf977532a15b1cb0ac18ada3c4b6246aa14701faa57f7565c18866a4',
    'collection.v1.json': '3040cb1bfa1141ee821767a5d0d1789e01b77ce30aeb720af6443da09f1dcd63',
    'continuous-rewards.v1.json': '7874ecc16d4d561ed6c7bc18fe97bc036c4a5bdad1e7a31b34df36984f58c8a6',
    'preferences.v1.json': 'd4978b257b803ead7675ece546b90592f919114348a97abeb102ced01c5d43cb',
    'rules.v1.json': 'b8ffb016788a31421a8db104fbf4bf96a18866b2b1b21959c51038154fb727f9',
}


@pytest.fixture
def main_rules():
    root = Path(__file__).resolve().parents[2] / 'taiko_bot/makina'
    files = {name: (root / name).read_bytes() for name in MAIN}
    assert {k: sha256(v).hexdigest() for k, v in files.items()} == MAIN
    return files


def test_offline_v1_still_matches_the_installed_business_rules(main_rules, monkeypatch):
    from taiko_bot.makina.rule_config import read

    monkeypatch.delenv('TAIKO_DA2_RUN_ID', raising=False)
    assert all(read(name) == json.loads(raw) for name, raw in main_rules.items())


@pytest.mark.usefixtures('score_contracts', 'empty_score_database')
@pytest.mark.skipif(not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 cluster')
def test_achievement_pages_keep_main_rule_rows_unchanged(main_rules, db, world):  # noqa: F811
    from da2.growth_rules import FILES, rule, seed
    from taiko_bot.makina.release_calendar import ANCHOR

    conn, run = db
    w = world(self_selected=True)
    w.now = ANCHOR + 300
    w.publish(w.now - 2)

    def snapshot():
        with conn, conn.cursor() as cur:
            cur.execute('SELECT name,digest,xmin::text FROM growth.rule_config WHERE run_id=%s ORDER BY name',
                        (run,))
            return cur.fetchall()

    before = snapshot()
    assert len(before) == len(main_rules) and set(FILES) == main_rules.keys()
    seed(conn, run, main_rules)
    # Even a new label alone would make this same-version snapshot conflict.
    key = 'achievements.v1.json'
    rewritten = main_rules[key].decode().replace('真希奈等级', '成长等级').encode()
    with pytest.raises(ValueError, match='immutable Makina rule snapshot changed'):
        seed(conn, run, {**main_rules, key: rewritten})
    installed = {name: rule(name) for name in FILES}
    assert installed == {name: json.loads(raw) for name, raw in main_rules.items()}
    families = {row[0]: row for row in installed['achievements.v1.json']['families']}
    assert families['makina_level'][2] == '真希奈等级'
    assert families['companion'][3] == '真希奈达到十级且羁绊达到五级'

    from taiko_bot.makina.collection_catalog import ACHIEVEMENTS, BY_NUMBER, stages
    old = tuple(stages(families.values()))
    assert ACHIEVEMENTS[:len(old)] == old
    assert [s.threshold for s in old if s.family == 'makina_level'] == [5, 10, 20, 30]
    assert [(s.id, s.item_id) for s in old if s.family == 'companion'] == [('companion_2', 'lasting_partner')]
    for number, key, name, _, price in installed['collection.v1.json']['titles']:
        title = BY_NUMBER[number]
        assert (title.id, title.name, title.price) == (key, name, price)
    assert BY_NUMBER[17].description == '一起走到成长 10 级、羁绊 5 级的纪念。'
    index = asyncio.run(w.command('makina 成就 5'))
    assert '成长等级' in index and '真希奈等级' not in index
    levels = asyncio.run(w.command('makina 成就详情 12'))
    assert '成长等级' in levels and '累计经验达到的等级' in levels
    partner = asyncio.run(w.command('makina 成就详情 14'))
    assert '成长等级达到十级且羁绊等级达到五级' in partner
    assert '称号奖励 · 长久伙伴' in partner
    assert snapshot() == before
