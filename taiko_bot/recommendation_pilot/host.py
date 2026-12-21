"""Explicit center-host pilot adapter; invoked only after the existing read authorization."""
from copy import deepcopy
from importlib import import_module
import os
from pathlib import Path
from datetime import datetime, timezone

from .bot import parse_request, render
from .cohort import catalog_revision, load_artifact
from .feedback import FeedbackStore
from .models import run_models


def threaded(tail):
    """Whether this pilot command is the V2 one, whose calculation must not hold the event loop."""
    return [part.lower() for part in tail.split()[:2]] == ['试点', 'v2']


def handle(tail, *, actor, principal, current, profile, verify):
    if threaded(tail):
        # Its own switch: turning this one on does not enable the older pilots.
        from .ease_v2_bot import DISABLED, handle as handle_ease
        return handle_ease(tail, current=current, verify=verify) if profile == 'center' else DISABLED
    if os.getenv('TAIKO_RECOMMENDATION_PILOT') != '1':
        return '推荐试点尚未启用；原推荐命令仍可使用。'
    if profile != 'center':
        return '本轮试点仅支持中心 Bot；客户端仍使用原推荐。'
    if tail.split()[:2] == ['试点', 'R1.8']:
        from .pb_bot_r18 import handle as handle_r18
        targets = import_module('taiko_bot.runtime.player.center.recommendation_support.target_recommend')
        try:
            return handle_r18(tail, current=current, root=targets.BASE,
                bundle_path=os.getenv('TAIKO_R18_PB_BUNDLE'), verify=verify)
        except (OSError, ValueError, TypeError, KeyError):
            return 'R1.8候选材料不可用或已过期。用法：推荐歌曲 试点 R1.8 Full PB [stable|challenge] [1-4]。'
    if tail.split()[:2] == ['试点', 'R1.7.3']:
        from .pb_bot_r173 import handle as handle_pb
        targets = import_module('taiko_bot.runtime.player.center.recommendation_support.target_recommend')
        try:
            return handle_pb(tail, current=current, root=targets.BASE,
                bundle_path=os.getenv('TAIKO_R173_PB_BUNDLE'), verify=verify)
        except (OSError, ValueError, TypeError, KeyError):
            return 'PB试点材料不可用或已过期。用法：推荐歌曲 试点 R1.7.3 M0|M1|M2|M3 PB [1-4页]；原推荐仍可使用。'
    from taiko_bot.settings import get_settings
    store = FeedbackStore(get_settings().storage_dir / 'recommendation-pilot')
    if tail.startswith('反馈'):
        parts = tail.split()
        if len(parts) != 4:
            return '用法：推荐歌曲 反馈 <会话> <序号> <选项>'
        try:
            verify()
            return store.record(actor, principal, parts[1], int(parts[2]), parts[3])
        except ValueError as error:
            return str(error)
    try:
        optimization = tail.split()[:2] == ['试点', 'R1.1']
        refinement = len(tail.split()) > 1 and tail.split()[1] in ('R1.2', 'R1.2-A', 'R1.2-B', 'R1.2-C')
        adaptive = tail.split()[:2] == ['试点', 'R1.3']
        native_cohort = tail.split()[:2] == ['试点', 'R1.4']
        unified_cohort = tail.split()[:2] == ['试点', 'R1.5']
        quality_cohort = tail.split()[:2] == ['试点', 'R1.6']
        if quality_cohort:
            from .cohort_bot_r16 import parse_cohort_request
            request = parse_cohort_request(tail)
        elif unified_cohort:
            from .cohort_bot_r15 import parse_cohort_request
            request = parse_cohort_request(tail)
        elif native_cohort:
            from .cohort_bot_r14 import parse_cohort_request
            request = parse_cohort_request(tail)
        elif adaptive:
            from .adaptive_bot_r13 import parse_adaptive_request
            request = parse_adaptive_request(tail)
        elif refinement:
            from .refinement_bot import parse_refinement_request
            request = parse_refinement_request(tail)
        elif optimization:
            from .optimization_bot import parse_optimization_request
            request = parse_optimization_request(tail)
        else:
            request = parse_request(tail)
    except ValueError as error:
        return str(error)
    base = 'taiko_bot.runtime.player.center.recommendation_support.'
    calculator = import_module(base + 'score_calculator')
    targets = import_module(base + 'target_recommend')
    root = targets.BASE
    paths = {name: root / 'songs' / name for name in (
        'rating_structured_with_ids.json', 'song_data.json', 'taiko_goku_onis.json')}
    raw_path = root / 'songs/song_data_raw.json'
    if raw_path.exists():
        paths[raw_path.name] = raw_path
    before = catalog_revision(paths)
    records = current.get('songs', [])
    if request.target_key:
        result = targets.compute_target_recommendations_from_userdata(current, request.target_key)
        rows = deepcopy(result.rows)
        for row in rows:
            row['target_key'] = request.target_key
    else:
        rows = calculator.compute_recommendations_from_records(records, best_key=request.basis,
                                                                limit=20, json_path=targets.RATING_PATH)
        # PB is display context only, exact chart identity only. M0 candidate algorithm untouched.
        rows = deepcopy(rows)
        scores = {}
        for record in records:
            try:
                key = int(record['song_no']), int(record['level'])
                score = int(record['high_score'])
            except (KeyError, TypeError, ValueError):
                continue
            scores[key] = max(scores.get(key, 0), score)
        for row in rows:
            row['score'] = scores.get((row['song_id'], row['level']))
    artifact = None
    position = None
    artifact_path = os.getenv('TAIKO_COHORT_ARTIFACT')
    if not refinement and not adaptive and not native_cohort and not unified_cohort and not quality_cohort and request.model != 'M0' and artifact_path:
        try:
            artifact = load_artifact(Path(artifact_path))
            from sakura_taiko_core.rating.v1 import aggregate_topN_value
            rating_rows = calculator.compute_all_from_userdata_records(
                records, targets.RATING_PATH, collapse_duplicate_versions=False)
            position = aggregate_topN_value(rating_rows, 'AI_rating', 20) if rating_rows else None
        except (OSError, ValueError, TypeError):
            artifact = None
    if catalog_revision(paths) != before:
        return '曲库正在更新，请稍后重新获取试点推荐。'
    binding_status = None
    if quality_cohort:
        from .cohort_bot_r16 import prepare_cohort, render_cohort
        quality_result, binding_status, quality_references = prepare_cohort(rows,current=current,
            catalog_revision=before,request=request,bundle_path=os.getenv('TAIKO_R16_COHORT_BUNDLE'),
            as_of=datetime.now(timezone.utc))
        selected = quality_result['models'][request.model]
    elif unified_cohort:
        from .cohort_bot_r15 import prepare_cohort, render_cohort
        unified_result, binding_status, unified_references = prepare_cohort(rows,current=current,
            catalog_revision=before,request=request,bundle_path=os.getenv('TAIKO_R15_COHORT_BUNDLE'),
            as_of=datetime.now(timezone.utc))
        selected = unified_result['models'][request.model]
    elif native_cohort:
        from .cohort_bot_r14 import prepare_cohort, render_cohort
        native_result, binding_status, native_references = prepare_cohort(rows,current=current,
            catalog_revision=before,request=request,bundle_path=os.getenv('TAIKO_R14_COHORT_BUNDLE'),
            as_of=datetime.now(timezone.utc))
        selected = native_result['models'][request.model]
    elif adaptive:
        from .adaptive_bot_r13 import prepare_adaptive, render_adaptive
        def expanded_pool():
            if request.mode != '专项' or request.model != 'R1.3':
                return []
            expanded = deepcopy(calculator.compute_recommendations_from_records(records,
                best_key=request.basis, limit=60, json_path=targets.RATING_PATH))
            for row in expanded:
                row['score'] = scores.get((row['song_id'], row['level']))
            return expanded
        adaptive_result, binding_status = prepare_adaptive(rows,current=current,
            catalog_revision=before,request=request,bundle_path=os.getenv('TAIKO_R13_DISCOVERY_BUNDLE'),
            r12_bundle_path=os.getenv('TAIKO_R12_REVIEW_BUNDLE'),candidate_pool=expanded_pool,
            as_of=datetime.now(timezone.utc))
        selected = adaptive_result['models'][request.model]
    elif refinement:
        from .refinement_bot import prepare_refinement, render_refinement
        compared, binding_status = prepare_refinement(rows, current=current,
            catalog_revision=before, request=request, bundle_path=os.getenv('TAIKO_R12_REVIEW_BUNDLE'),
            as_of=datetime.now(timezone.utc))
        selected = compared[request.model]
    elif optimization:
        from .optimization_bot import prepare_comparison, render_optimization
        compared = prepare_comparison(rows, artifact=artifact,
            rating_position=position, catalog_revision=before, as_of=datetime.now(timezone.utc))
        selected = compared[request.model]
    else:
        selected = run_models(rows, artifact=artifact, rating_position=position,
                              catalog_revision=before)[request.model]
    if (optimization or refinement or adaptive or native_cohort or unified_cohort or quality_cohort) and catalog_revision(paths) != before:
        return '曲库正在更新，请稍后重新获取试点推荐。'
    verify()
    token = store.create(actor, principal, selected, model=request.model, mode=request.mode, revision=before,
                         experiment_version='bot-r1.6' if quality_cohort else 'bot-r1.5' if unified_cohort else 'bot-r1.4' if native_cohort else 'bot-r1.3' if adaptive else 'bot-r1.2' if refinement else 'bot-r1.1' if optimization else 'bot-r0-r1')
    if quality_cohort:
        return render_cohort(quality_result,request,status=binding_status,references=quality_references,token=token)
    if unified_cohort:
        return render_cohort(unified_result,request,status=binding_status,references=unified_references,token=token)
    if native_cohort:
        return render_cohort(native_result,request,status=binding_status,references=native_references,token=token)
    if adaptive:
        return render_adaptive(adaptive_result, request, token=token)
    if refinement:
        return render_refinement(selected, request, token=token, binding_status=binding_status)
    if optimization:
        return render_optimization(selected, request, token=token)
    return render(selected, request, token=token)
