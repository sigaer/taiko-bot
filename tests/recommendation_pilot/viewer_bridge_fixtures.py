"""Synthetic frozen actions shared by API tests and public example generation."""
from taiko_bot.portfolio.acceptance import digest


def frozen_material():
    labels = {'pb': ('当前 PB 900,000', '稳定达到 910,000 分'),
              'flag': ('粉雅，当前 900000 分', '取得紫雅'),
              'specialist': ('当前 PB 900,000', '练习复合 · 突破'), 'crown': ('已通关', '全连 FC')}
    pool = []
    for module, (status, goal) in labels.items():
        for n in range(1, 53):
            pool.append(dict(actionId=digest([module, n]), chart_id=f'song:{n}:course:4', family=str(n),
                             module=module, kind=module+'_goal', title=f'示例歌曲 {n:02}', course=4, stars=9,
                             currentScore=900000, target=910000, challenge=920000 if module == 'pb' else None,
                             status=status, goal=goal, reason='由当前冻结成绩和训练目标形成的推荐。',
                             lifecycle={'field': 'high_score', 'threshold': 910000, 'internal': '/private/path'},
                             weak_dimensions=['complex'] if module == 'specialist' else [],
                             evidence=dict(confidence='medium', summary='合成示例证据摘要。',
                                           b4={'actionability': {'readiness': 'ready_now'}},
                                           details={'scoreCeiling': 1000000, 'observedRank': 5, 'targetRank': 6,
                                                    'scoreline': 910000, 'dimension': 'complex',
                                                    'fit': {'stage': '突破', 'trainingMode': '练习'},
                                                    'core': {'kind': 'full_combo', 'gap': 3},
                                                    'otherPlayer': 'PRIVATE_PLAYER', 'path': '/private/path',
                                                    'raw': {'credential': 'PRIVATE_SECRET'}})))
    return dict(catalogRevision='sha256:'+'c'*64, cohortRevision='cohort-example-v1', coreVersion='1',
                modelVersions={'test': '1'}, scoringAssumption={'roll': 20}, candidatePool=pool)
