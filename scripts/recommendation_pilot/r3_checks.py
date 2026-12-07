"""Independent checks on an executable candidate material and its displayed page."""
from collections import Counter
from taiko_bot.portfolio.crown import next_crown
from taiko_bot.portfolio.inputs import action_id
from taiko_bot.portfolio.r3_quality_scores import metadata, RANK_KEYS


def validate(data, pool, shown, tiers, readiness):
    records = {c.chart_id:c for c in data.snapshot.charts}
    scoring = metadata(data.songs)
    checks = Counter()
    for a in pool:
        c = records[a['chart_id']]
        details = a['evidence']['details']
        assert a['actionId']==action_id(a) and a['family']==c.family
        assert details['chartSourceHash']==data.index[c.chart_id]['sourceHash']
        module, kind = a['module'], a['kind']
        if module in ('flag','pb'):
            target = a['target']
            assert type(target) is int and target>=760000 and c.current_pb < target
            checks['score_targets'] += 1
            if module=='flag':
                rank=c.record['best_score_rank']
                assert a['lifecycle']==dict(field='best_score_rank',threshold=rank+1)
                raw=scoring[(int(c.chart_id.split(':')[1]),c.course)]
                assert target==raw['rating_scores'][RANK_KEYS[rank-1]]
            else:
                assert a['lifecycle']==dict(field='high_score',threshold=target)
                limit=details['scoreCeiling']
                assert target<=limit and (not a['challenge'] or target<a['challenge']<=limit)
        if module=='crown':
            assert kind==next_crown(c.record)
            if kind=='dondaful_combo':
                obs=details['dfAttempt']
                assert obs['ng']==0 and 1<=obs['ok']<=3 and obs['ok']*200<=obs['notes']
                assert obs['sourceHash']==data.index[c.chart_id]['sourceHash']
            checks[kind] += 1
        if details.get('model') in ('single-axis-r3','public-foundation-r3'):
            assert not a['weak_dimensions'] and not a['evidence'].get('b4')
            checks[details['model']]+=1
        if kind=='explore_chart':
            assert a.get('target') is None and a.get('challenge') is None
    a_cards=[a for a in shown if tiers[a['actionId']]=='A']
    assert 2*sum(readiness(a)=='ready_now' for a in a_cards)>=len(a_cards)
    assert len(shown)==len({a['family'] for a in shown})
    return dict(checks)
