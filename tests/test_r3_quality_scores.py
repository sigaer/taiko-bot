from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from taiko_bot.portfolio.r3_quality_crown import df_numeric, df_observation
from taiko_bot.portfolio.r3_quality_scores import (
    RANK_KEYS, badge_action, local_pb, local_support, next_badge, valuable,
)
from taiko_bot.portfolio.contracts import ChartContext

NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)


def chart(song=1, score=751000, **record):
    return ChartContext(f'song:{song}:course:2', f'song:{song}', 'fixture', 2, 3, score,
                        dict(song_no=song, level=2, high_score=score, **record), {})


def test_reference_is_a_filter_not_a_target():
    assert not valuable(745000, 759999, 1000000, .02)
    assert valuable(745000, 760000, 1000000, .02)
    assert valuable(745000, 760001, 1000000, .02)
    assert not valuable(990000, 990010, 1000000, .001)
    assert not valuable(690000, 770000, 760000, .001)
    c = chart(score=680670, clear_cnt=0)
    assert local_pb(c, dict(localUpper=703200, scoreCeiling=1000000, localIQR=.02), True) is None
    assert local_pb(c, dict(localUpper=780000, scoreCeiling=1000000, localIQR=.02), True).target == 780000


@pytest.mark.parametrize('rank', range(1,8))
def test_all_official_next_badge_lines(rank):
    rows = dict(rating_scores={key:500000+i*75000 for i,key in enumerate(RANK_KEYS)})
    assert next_badge({'best_score_rank':rank}, rows,'wahlap') == (
        rank+1, RANK_KEYS[rank-1], rows['rating_scores'][RANK_KEYS[rank-1]])


def test_rank_must_be_known_and_bound():
    raw = dict(rating_scores={k:500000+i*70000 for i,k in enumerate(RANK_KEYS)})
    for rank in (None,0,8,'?',True):
        assert next_badge(dict(best_score_rank=rank),raw,'wahlap') is None
    assert next_badge(dict(best_score_rank=1),raw,'hiroba') is None
    raw['rating_scores']['baicui'] = raw['rating_scores']['ziya']
    assert next_badge(dict(best_score_rank=2),raw,'wahlap') is None


def test_local_independent_families_and_non_b4_score():
    c = chart(score=756000)
    own = (c, 1000000, 300, 5.3, NOW)
    peers = [(chart(i, 790000+i),1000000,300,5.3,NOW) for i in (2,3,4)]
    assert local_support(own, [own, peers[0],peers[0],peers[1]]) is None
    result = local_support(own,[own,*peers])
    assert result['independentFamilies'] == 3
    action = local_pb(c,result,True)
    assert c.current_pb < action.target <= result['localUpper']
    assert not action.evidence.b4 and action.challenge is None
    assert action.lifecycle.field == 'high_score'


@pytest.mark.parametrize('ok,ng,notes,expected', [
    (0,0,500,False), (1,0,199,False), (1,0,200,True), (1,1,300,False),
    (3,0,600,True), (3,0,599,False), (4,0,1000,False)])
def test_df_exact_boundaries(ok,ng,notes,expected):
    assert df_numeric(notes-ok-ng,ok,ng,notes) is expected


def test_df_single_play_and_route_binding():
    def observe(stages=1, source='wahlap', branching=False, df=0, age=1):
        c = chart(full_combo_cnt=1,dondaful_combo_cnt=df,stage_cnt=stages,good_cnt=199,ok_cnt=1,
                  ng_cnt=0,combo_cnt=200,update_datetime=(NOW-timedelta(days=age)).isoformat())
        return df_observation(SimpleNamespace(as_of=NOW.isoformat()), c, dict(branching=branching,max_combo=200),
                              dict(notes=200,sourceHash='chart-hash'),source)
    assert observe()['ok'] == 1
    assert observe(stages=2) is None
    assert observe(source='hiroba') is None
    assert observe(branching=True) is None
    assert observe(df=1) is None
    assert observe(age=91) is None


def test_flag_below_reference_or_beyond_independent_support(monkeypatch):
    from taiko_bot.portfolio import r3_quality_scores as rules
    monkeypatch.setattr(rules,'score_ceiling',lambda _: 1000000)
    current = chart(score=715000)
    support = dict(localUpper=780000)
    assert badge_action(current,{},(4,'yincui',759999),support,True,NOW) is None
    assert badge_action(current,{},(4,'yincui',780001),support,True,NOW) is None
    action = badge_action(current,{},(4,'yincui',760000),support,True,NOW)
    assert action.target == 760000 and action.lifecycle.threshold == 4 and not action.evidence.b4


def test_badge_support_requires_multiple_successful_comparable_families():
    from taiko_bot.portfolio.r3_quality_scores import local_badge_support
    own = (chart(score=790000),1000000,300,5.,NOW)
    def reference(i, badge):
        return (chart(i, 830000, best_score_rank=badge),1000000,300,5.,NOW)
    peers = [reference(i,5) for i in (2,3,4)]
    step = (5,'jinya',800000)
    assert local_badge_support(own, [own,*peers[:2],peers[0]], step) is None
    support = local_badge_support(own,[own,*peers],step)
    assert support['demonstratedThreshold'] == 800000
    assert local_badge_support(own,[own,*peers,reference(5,None),reference(6,3)],step) is None
    assert local_badge_support(own,peers,(5,'jinya',825000)) is None


@pytest.mark.parametrize('metadata,changes,expected', [
    ({}, {}, True),
    ({'branching': True}, {}, False),
    ({'branching': None}, {}, False),
    ({}, {'error': 'branch_route_unspecified'}, False),
    ({}, {'routes': {'N': {}}}, False),
    ({}, {'noteSignature': ''}, False),
    ({}, {'timing': {'sourceHash': 'other', 'notes': 300}}, False),
    ({}, {'notes': 299}, False),
])
def test_local_pb_route_evidence(metadata, changes, expected):
    from taiko_bot.portfolio.r3_quality_scores import single_route
    structure = dict(notes=300, sourceHash='hash', noteSignature='signature',
                     timing=dict(notes=300, sourceHash='hash'))
    assert single_route(dict(max_combo=300, **metadata), dict(structure, **changes)) is expected


def test_parser_bound_pb_uses_same_peer_count_value_and_expiry(monkeypatch):
    from taiko_bot.portfolio import r3_quality_scores as rules
    monkeypatch.setattr(rules, 'score_ceiling', lambda raw: 1_000_000)
    charts = [chart(song, pb, update_datetime=NOW.isoformat()) for song, pb in
              ((1, 780000), (2, 820000), (3, 830000), (4, 840000))]
    metadata = {c.chart_id: dict(max_combo=300) for c in charts}
    index = {c.chart_id: dict(notes=300, sourceHash=c.chart_id, noteSignature='signature',
                              timing=dict(sourceHash=c.chart_id, notes=300, whole=dict(peak4sHz=4.5)))
             for c in charts}
    def evaluate():
        entries = rules.local_rows(charts, metadata, index, NOW)[2, 3]
        return rules.local_support(entries[0], entries)
    support = evaluate()
    action = rules.local_pb(charts[0], support, True)
    assert action.target == 800000 and not action.evidence.b4
    assert support['independentFamilies'] == 3
    assert support['evidenceValidUntil'] == (NOW + timedelta(days=90)).isoformat()
    index[charts[-1].chart_id]['error'] = 'branch_route_unspecified'
    assert evaluate() is None
