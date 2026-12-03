"""Private, explicitly authorized real-chart review; never imported by Bot runtime.

Run with the existing memory wrapper and -I. Publication reads are leased but
never recovered/adopted. Output contains private derived scores: outside Git only.
"""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
MODELS = ('M0', 'M1', 'M2', 'M3')
DIFFICULTY = {1: '简单', 2: '普通', 3: '困难', 4: '魔王', 5: '里魔王'}
DIMENSIONS = ('大歌力', '体力', '高速处理', '精度力', '节奏处理', '复合处理')
MODE_NAMES = {'goku': '冲分·极', 'jinya': '冲分·金雅', 'full_combo': '皇冠·FC',
    'dondaful': '皇冠·DF', 'six:rating': '综合六维', 'six:stamina': '专项·体力',
    'six:speed': '专项·高速', 'six:rhythm': '专项·节奏', 'six:complex': '专项·复合',
    'six:accuracy_power': '专项·精度', 'six:daigouryoku': '专项·大歌力'}


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                            separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def capture(store):
    """Use existing manifest/object validation with an existing read-only lock.

    PublicationStore.shared can recover a pending write. This export explicitly
    refuses that state instead; opening an absent lock cannot create it.
    """
    with (store.base / 'lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        if (store.base / 'pending.json').exists():
            raise ValueError('Publication pending; retry after its normal writer finishes')
        store._mode, store._lease_token = 'shared', object()
        try:
            view = store.reader()
            if view.manifest is None:
                raise ValueError('An existing committed Publication is required')
            raw = view.current_raw()
            return view.decoded(), dict(playerId=store.identity,
                publication=view.publication, scoreSha256=sha256(raw).hexdigest(),
                fileTimes=view.file_times('current'),
                timeSemantics='Publication filesystem time, not last play time')
        finally:
            store._mode, store._lease_token = None, None


def bootstrap(center, output):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT))
    os.environ.update(TAIKO_CENTER_ROOT=str(center), TAIKO_COMPUTE_ONLY='1',
                      TAIKO_RUNTIME_ENV_FILE=str(output / 'absent.env'))
    spec = importlib.util.spec_from_file_location('sakura_taiko_core',
        ROOT / 'packages/sakura-taiko-core/core/__init__.py',
        submodule_search_locations=[str(ROOT / 'packages/sakura-taiko-core/core')])
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)


def legacy_exclusions(reviews, aliases):
    """Conservative review suppression only; never a verified identity/label link."""
    excluded, unresolved = set(), []
    for review in reviews:
        if not review.reviewed:
            continue
        hints = re.findall(r'(?:^|-)([0-9]+)-([1-5])(?:-|$)', review.case_id)
        if not hints:
            unresolved.append(review.case_id)
        for song, _ in hints:
            excluded.add(int(song))
            excluded.add(int(aliases.get(song, song)))
    return excluded, unresolved


def select_cases(pools, authority, limit=25, excluded_songs=()):
    """Round robin existing outputs; no new scoring or fabricated targets.

    Each pool alternates played/unplayed and largest/smallest numeric gaps.
    This is review sampling, not a change to any model's output or rank.
    """
    buckets = []
    for mode, rows in pools.items():
        eligible = []
        for rank, row in enumerate(rows, 1):
            if row['song_id'] in excluded_songs:
                continue
            chart = authority['charts'].get(f"{row['song_id']}:{row['level']}")
            if chart and chart['exists'] and chart['policies']['cn_current_playable']['eligible']:
                eligible.append((mode, rank, row, chart))
        played = [x for x in eligible if x[2].get('score') is not None]
        unplayed = [x for x in eligible if x[2].get('score') is None]
        played.sort(key=lambda x: (x[2].get('target_score') or x[2]['score']) - x[2]['score'])
        ordered = []
        while played or unplayed:
            if played:
                ordered.append(played.pop())
            if unplayed:
                ordered.append(unplayed.pop(0))
            if played:
                ordered.append(played.pop(0))
        buckets.append(ordered)
    selected, seen, songs = [], set(), set()
    # Prefer different songs; only relax song diversity after all pools exhausted.
    deferred = []
    while any(buckets) and len(selected) < limit:
        for bucket in buckets:
            if not bucket or len(selected) >= limit:
                continue
            item = bucket.pop(0)
            chart = item[3]
            if chart['chartId'] in seen:
                continue
            if chart['songId'] in songs:
                deferred.append(item)
                continue
            selected.append(item); seen.add(chart['chartId']); songs.add(chart['songId'])
    for item in deferred:
        if len(selected) < limit and item[3]['chartId'] not in seen:
            selected.append(item); seen.add(item[3]['chartId'])
    return selected


def render(report):
    p = report['player']
    lines = ['# BOT-R1.1 Real Chart Owner Review', '',
        f"授权玩家：鼓众 ID {p['playerId']}；V1 AI Top20 Rating **{p['rating']:.4f}**。",
        f"成绩发布文件时间（非演奏时间）：{p['publicationTime']}；Publication sequence {p['publication']['sequence']}。", '',
        '本表仅抽样真实 M0 候选供审阅，不是通过 A 组门槛的优先尝试清单。真实 Cohort 全部 unavailable，M1/M2/M3 逐字段、原排名回退 M0；相同输出只需评价一次，不要求选择更优模型。', '',
        '未玩表示授权快照没有该谱面成绩，不证明从未演奏。缺失 PB/皇冠/数值目标用“未知/—”表示；不会填 0。原 M0 指数保留于 JSON，未验证为个人成功率。', '',
        '六维（现有 V1 各维 Top20）：' + '；'.join(f'{k}={v:.4f}' for k,v in p['sixDimensions'].items()), '',
        '谱面链接定位具体难度，可查看谱面图及歌曲资源。BPM/音符数取公共谱面元数据；原始密度等指标与六维匹配诊断见完整 JSON，不臆测音型。', '',
        '| # | 真实歌曲 / 难度 / 星级 | 类型 | PB / 皇冠 | Bot 原目标 | M0 目标 / 分差 | M1 | M2 | M3 | Cohort |',
        '|---|---|---|---|---|---|---|---|---|---|']
    for i,c in enumerate(report['cases'],1):
        target = c['originalTarget']['score']
        text = str(target) if target is not None else c['originalTarget']['text'] or '—'
        gap = c['targetGap']
        action = text + (f' / +{gap:,}' if gap is not None else ' / —')
        pb = f"{c['pb']:,}" if c['pb'] is not None else '未玩/无记录'
        crown = c['crown']['display']
        title = c['title'].replace('|','\\|')
        lines.append(f"| {i} | [{title}]({c['chartUrl']}) / {c['difficultyName']} / ★{c['star']} | {MODE_NAMES[c['mode']]} | {pb} / {crown} | {text} | {action} | {action} ↩M0 | {action} ↩M0 | {action} ↩M0 | unavailable |")
    lines += ['', '## 谱面身份、实际信息与评价填写', '',
        '仅填写总体合理性、目标太高/太低、想试试/不喜欢歌曲/暂时不想练和原因。兴趣与能力分开；无真实试打结果不填写预测误差或接受率。', '']
    for i,c in enumerate(report['cases'],1):
        lines += [f"### {i}. {c['title']} · {c['difficultyName']}", '',
            f"Canonical Chart ID：`{c['canonicalChartId']}`；原入口 `{c['mode']}` 排名 #{c['originalRank']}。",
            f"BPM：{c['chartInfo']['bpm']}；该难度最大连击：{c['chartInfo']['maxCombo']}。",
            c['reason'], f"案例键：`{c['caseId']}`；精确评价键：`{c['exactReviewKey']}`。", '',
            '评价：____；目标高低：____；兴趣反馈：____；原因/建议：____', '']
    lines += ['## 范围与限制', ''] + ['- '+x for x in report['limitations']]
    lines += ['', f"评审曲库 Revision：`{report['catalog']['catalogRevision']}`。仅本次现有 Builder 私有快照，未激活生产。", '',
        '完整 JSON：real-owner-review.json（含完整原入口模型输出、选样位置、身份与输入哈希；仅本机私有保存）。', '']
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--player-id', required=True)
    parser.add_argument('--center', type=Path, required=True)
    parser.add_argument('--authority', type=Path, required=True)
    parser.add_argument('--prior-reviews', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.player_id.isdecimal():
        raise ValueError('Explicit numeric authorized player ID required')
    output, center = args.output.resolve(), args.center.resolve()
    if output.is_relative_to(ROOT) or output.is_relative_to(center):
        raise ValueError('Private output must be outside source and production trees')
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(output, 0o700)
    bootstrap(center, output)
    # No production writes, network calls or subprocesses during score analysis.
    def guard(event, values):
        if event in ('socket.connect', 'socket.getaddrinfo', 'subprocess.Popen'):
            raise PermissionError('Offline review only')
        if event in ('os.mkdir', 'os.remove', 'os.rename', 'os.rmdir'):
            if isinstance(values[0], (str, bytes)) and Path(os.fsdecode(values[0])).resolve().is_relative_to(center):
                raise PermissionError('Production mutations forbidden')
        if event == 'open' and isinstance(values[0], (str, bytes)):
            path = Path(os.fsdecode(values[0])).resolve()
            mode, flags = values[1:3]
            if path.is_relative_to(center) and ((isinstance(mode,str) and any(c in mode for c in 'wax+')) or flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC)):
                raise PermissionError('Production writes forbidden')
            private = center / 'userdata'
            allowed = (private / args.player_id, private / '.taiko-publications' / args.player_id)
            if path.is_relative_to(private) and not any(path.is_relative_to(p) for p in allowed):
                raise PermissionError('Other players are not authorized')
    sys.addaudithook(guard)
    from taiko_store.publication import PublicationStore
    from taiko_bot.runtime.player.center.recommendation_support import score_calculator as calc, target_recommend as targets
    from sakura_taiko_core.rating.v1 import aggregate_topN_value
    from taiko_bot.recommendation_pilot.optimization_bot import prepare_comparison
    from taiko_bot.recommendation_pilot.six_dimension import build_reference, chart_feature, match
    from taiko_bot.recommendation_pilot.cohort import catalog_revision
    from taiko_bot.recommendation_pilot.owner_reviews import load_owner_reviews
    from dataclasses import asdict
    data, provenance = capture(PublicationStore(center/'userdata', args.player_id))
    authority = json.loads(args.authority.read_text())
    reviews, review_hash = load_owner_reviews(args.prior_reviews)
    excluded, unresolved = legacy_exclusions(reviews, authority['aliases'])
    if authority['identityConflicts']:
        raise ValueError('Catalog identity conflicts')
    paths = {n: center/'songs'/n for n in ('song_data.json','rating_structured_with_ids.json','taiko_goku_onis.json')}
    raw_path = center/'songs/song_data_raw.json'
    if raw_path.exists():
        paths[raw_path.name] = raw_path
    for source in authority['sourceManifest']:
        if 'name' not in source:
            if source.get('complete') is not True:
                raise ValueError('Incomplete official catalog listing')
            continue
        path = center/'songs'/(source['name']+'.json')
        if sha256(path.read_bytes()).hexdigest() != source['sha256']:
            raise ValueError('Authority metadata differs from current public inputs')
    before = catalog_revision(paths)
    rating_path = paths['rating_structured_with_ids.json']
    records = data['songs']
    best = targets._build_best_entry_map(records)
    results = calc.compute_all_from_userdata_records(records, rating_path, collapse_duplicate_versions=False)
    rating = aggregate_topN_value(results, 'AI_rating', 20)
    dimensions = {k: aggregate_topN_value(results, k, 20) for k in DIMENSIONS}
    stats, songs, table = calc.build_all_stats_from_records(records, rating_path)
    reference = build_reference(stats, basis='rating', default_ids=calc.identity_inputs()[0])
    features = {(s['id'],s['level']): chart_feature(s) for s in songs.values()}
    raw_features = {(s['id'],s['level']): s for s in songs.values()}
    pools = {}
    for key in ('goku','jinya','full_combo','dondaful'):
        pools[key] = deepcopy(targets.compute_target_recommendations_from_userdata(data,key,limit=20).rows)
        for row in pools[key]:
            row['target_key'] = key
    for basis in ('rating','stamina','speed','rhythm','complex','accuracy_power','daigouryoku'):
        rows = calc.compute_recommendations_from_records(records,best_key=basis,limit=20,json_path=rating_path)
        for row in rows:
            entry = best.get((row['song_id'],row['level']))
            row['score'] = entry.get('high_score') if entry else None
        pools['six:'+basis] = rows
    now = datetime.now(timezone.utc)
    comparisons = {mode: prepare_comparison(rows,artifact=None,rating_position=rating,
        catalog_revision=before,as_of=now) for mode,rows in pools.items()}
    assert all(out[m] == pools[mode] for mode,out in comparisons.items() for m in MODELS)
    meta = {int(s['id']):s for s in authority['songs']}
    cases = []
    for mode,rank,row,chart in select_cases(pools,authority,excluded_songs=excluded):
        sid,level = row['song_id'],row['level']
        song = meta[sid]
        entry = best.get((sid,level))
        pb = entry.get('high_score') if entry else None
        if row.get('score') != pb:
            raise ValueError('M0/PB identity mismatch')
        crown = {k: entry.get(k) if entry else None for k in ('clear_cnt','full_combo_cnt','dondaful_combo_cnt')}
        crown['display'] = ('未知' if not entry else 'DF' if crown['dondaful_combo_cnt'] else 'FC' if crown['full_combo_cnt'] else 'Clear' if crown['clear_cnt'] else '未通关')
        def by_level(value):
            if isinstance(value,dict): return value.get(str(level),value.get(level))
            # Same explicit course order as Viewer getFumenComboLabel.
            if isinstance(value,list): return value[level-1] if len(value)>=level else None
            return value
        c = dict(mode=mode,originalRank=rank,canonicalChartId=chart['chartId'],songId=sid,
            title=song.get('song_name') or song['song_name_jp'],titleJP=song['song_name_jp'],
            difficulty=level,difficultyName=DIFFICULTY[level],star=chart['officialStar'],
            chartUrl=f'https://viewer.sakura-bot.cn/songs/{sid}?difficulty={level}',
            chartInfo=dict(bpm=song.get('bpm'),maxCombo=by_level(song.get('max_combo')),
                           rawModelFeatures=raw_features.get((sid,level))),
            pb=pb,crown=crown,played=entry is not None,
            originalTarget=dict(score=row.get('target_score'),text=row.get('target_text')),
            targetGap=(row['target_score']-pb) if pb is not None and row.get('target_score') is not None else None,
            models={m:comparisons[mode][m][rank-1] for m in MODELS},
            cohort=dict(status='unavailable',reason='Agent/Bot identity + Rating kernel/dedup + observation semantics unverified'),
            sixDimensionMatch=match(reference,features.get((sid,level)),table),
            reason=('原 Bot 正式目标候选；请结合谱面和个人经验评价目标。' if not mode.startswith('six:') else '原 Bot 六维候选；该入口未给数值冲分目标，未额外补造。'),
            review=dict(status='pending',plausibility=None,targetAssessment=None,interest=None,notes=None))
        c['caseId'] = 'r11-real-'+digest([provenance['scoreSha256'],chart['chartId'],mode])[:20]
        if mode.startswith('six:'):
            c['reason'] = (f"{MODE_NAMES[mode]}原候选，原匹配档为" + ('strict' if row.get('is_in_strict_range') else 'loose')
                + '；该入口未给数值目标，六维匹配本身不证明目标可达。')
        elif c['targetGap'] is not None:
            c['reason'] = f"{MODE_NAMES[mode]}原入口候选，距正式目标 {c['targetGap']:,} 分；请判断这个具体差距是否值得尝试。"
        c['exactReviewKey'] = digest(dict(playerSnapshot=provenance['scoreSha256'],catalog=authority['catalogRevision'],case=c))
        cases.append(c)
    if not 20 <= len(cases) <= 30:
        raise ValueError('Insufficient verified real candidates; do not fill with synthetic charts')
    if before != catalog_revision(paths):
        raise ValueError('Public catalog changed during run; retry')
    assert len({c['canonicalChartId'] for c in cases}) == len(cases)
    report = dict(schema='bot-r1.1-real-owner-review/1',generatedAt=now.isoformat(),
        implementation=dict(algorithmCandidateSha='54b4cfcabc7e73b8902f63b632d4c04fd36f70f6',
            m0BaseSha='67f0e5af6a6c2b4c4ca450f5e0121d9541e1465c',
            generatorSha256=sha256(Path(__file__).read_bytes()).hexdigest()),
        player=dict(provenance,rating=rating,sixDimensions=dimensions,
            ratingDefinition='Existing V1 AI Top20; original duplicate handling',
            publicationTime=datetime.fromtimestamp(provenance['fileTimes']['mtime'],timezone.utc).astimezone().isoformat(),
            sixDimensionReference=asdict(reference) if reference else None),
        catalog=dict(catalogRevision=authority['catalogRevision'],builder=authority['builder'],
                     sourceRevision=authority['sourceRevision'],
                     sourceManifest=authority['sourceManifest'],botInputRevision=before,
                     artifactSha256=sha256(args.authority.read_bytes()).hexdigest(),activated=False),
        cases=cases,fullModelOutputs=comparisons,
        priorReviewSuppression=dict(sourceSha256=review_hash,reviewedCount=sum(r.reviewed for r in reviews),
            excludedSongIds=sorted(excluded),unresolvedCaseIds=unresolved,
            policy='Conservatively omit numeric song/course hints and explicit aliases; never reuse labels from hints'),
        summary=dict(caseCount=len(cases),distinctSongs=len({c['songId'] for c in cases}),
            played=sum(c['played'] for c in cases),unplayed=sum(not c['played'] for c in cases),
            typeCounts=dict(Counter(c['mode'] for c in cases)),effectiveCohortCoverage=0,
            m0ExactFallback=True,priorityGroup=[],ownerJudgmentsReused=0),
        limitations=['只有一个授权玩家和一个当前快照，不能覆盖多玩家 Rating 或人为制造偏科画像。',
            'Cohort 仍缺验证；M1–M3 与 M0 相同，本表不能证明优化改善。Daily/Progress/Stretch 无可靠证据，不新增。',
            '选样优先覆盖原入口、已玩/未玩及数值目标分差两端；分差大小不是目标过高/过低结论。',
            f'旧185条评价未重新提交或覆盖。已保守排除旧案例歌曲编号线索及显式别名共{len(excluded)}个编号；仍有{len(unresolved)}条旧案例无数值谱面线索，不能证明跨数据完全去重。若识别为已审同一案例可跳过，不需重评；旧标签不按编号猜测复用。',
            '原 Bot 正式目标候选包含旧算法指数，保留用于复现，不解释为已校准成功概率。',
            '本表是评审抽样，不是 A 优先清单；专用证据未完整注册，A 组为空，不降低 Ready-Now 门槛。',
            '公开元数据与数值模型不是完整音型分析；谱面查看资源以页面实际提供为准。'])
    for name,value in (('real-owner-review.json',json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n'),('real-owner-review.md',render(report))):
        path=output/name
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as f: f.write(value)
    print(json.dumps(report['summary'],ensure_ascii=False))


if __name__ == '__main__':
    main()
