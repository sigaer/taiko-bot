"""Next crown from observed counters, with dedicated Core or verified-attempt evidence."""
from collections import Counter
from datetime import datetime

from .contracts import EvidenceBundle, ModuleResult, RecommendationAction, RecommendationLifecycle, plain
from ..recommendation_pilot.actionability import evaluate

FIELDS = {'clear': 'clear_cnt', 'full_combo': 'full_combo_cnt', 'dondaful_combo': 'dondaful_combo_cnt'}
LABELS = {'clear': ('未通关', '通关'), 'full_combo': ('已通关', '全连 FC'),
          'dondaful_combo': ('已全连', '全良 DF')}


def _count(record, field):
    value = record.get(field)
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    return value if type(value) is int and value >= 0 else None


def is_completed(kind, record):
    """Higher crowns also complete lower goals, including disjoint source counters."""
    kinds = tuple(FIELDS)
    return any((_count(record, FIELDS[k]) or 0) > 0 for k in kinds[kinds.index(kind):])


def next_crown(record):
    # Core progress uses the highest observed crown. Unknown higher counters
    # cannot establish that a lower goal is still open.
    for kind in reversed(FIELDS):
        count = _count(record, FIELDS[kind])
        if count is None:
            return None
        if count:
            return {'clear': 'full_combo', 'full_combo': 'dondaful_combo',
                    'dondaful_combo': None}[kind]
    return 'clear'


def _valid_judgements(record, total):
    values = [_count(record, key) for key in ('good_cnt', 'ok_cnt', 'ng_cnt', 'combo_cnt')]
    return (type(total) is int and total > 0 and all(v is not None and v <= total for v in values)
            and sum(values[:3]) > 0)


def prepare(snapshot, *, records, songs_dir):
    """Resolve only frozen played keys against the existing public scoreline index."""
    from sakura_taiko_core.recommendation import center
    from taiko_bot.runtime.player.center.recommendation_support import score_prediction_support as support
    from taiko_bot.runtime.player.center.recommendation_support.score_calculator import compute_all_from_userdata_records

    rating = songs_dir / 'rating_structured_with_ids.json'
    catalog = songs_dir / 'song_data.json'
    lookup = support._chart_resolver(songs_dir / 'taiko_goku_onis.json', catalog)
    features, _, table = support.load_rating_support(rating)
    best_map = support.build_best_entry_map(records, song_data_path=catalog)
    metadata = {}
    for chart in snapshot.charts:
        if not chart.record or chart.course not in (4, 5):
            continue
        key = (_count(chart.record, 'song_no'), chart.course)
        raw = lookup(*key, chart.title) if key[0] else None
        if raw and (int(raw['id']), int(raw['level'])) == key and not center._is_double_chart(raw):
            metadata[key] = raw
    ratings = compute_all_from_userdata_records(records, rating)
    profile = center.build_user_profile(ratings, best_map, metadata.values(), features)
    builders = {'full_combo': center._build_full_combo_row, 'dondaful_combo': center._build_dondaful_row}
    rows = {}
    for chart in snapshot.charts:
        kind = next_crown(chart.record)
        key = (_count(chart.record, 'song_no'), chart.course)
        if kind not in builders or key not in metadata or key not in features or not table or not ratings:
            continue
        raw = metadata[key]
        if not _valid_judgements(chart.record, raw.get('max_combo')):
            continue
        row = builders[kind](chart=raw, entry=plain(chart.record), profile=profile,
                             feature=features[key], const_table=table)
        if row and row['recommend_index'] > 0:
            rows[chart.chart_id] = dict(kind=kind, index=row['recommend_index'], gap=row['gap_text'],
                                        primary=row['_sort_gap_primary'], secondary=row['_sort_gap_secondary'])
    return dict(publication=snapshot.publication, fingerprint=snapshot.fingerprint,
                catalog_revision=snapshot.catalog_revision, rows=rows)


def _verified_attempts(snapshot, chart, kind, *, as_of=None):
    """Re-evaluate original scoped B4 evidence at this snapshot's observation time."""
    source = chart.evidence.get('crown_attempts')
    if not source:
        return {}
    action = plain(source.get('action', {}))
    evidence = plain(source.get('evidence', {}))
    if (action.get('canonicalChartId') != chart.chart_id or action.get('subtype') != kind
            or action.get('intent') != 'crown_completion' or action.get('region') != 'CN'
            or action.get('scoreRevision') != snapshot.context.get('score_revision', snapshot.fingerprint)
            or action.get('catalogRevision') != snapshot.catalog_revision):
        return {}
    evidence.setdefault('crown', {})['current'] = {k: is_completed(k, chart.record) for k in FIELDS}
    evaluation = evaluate(action, evidence, as_of=as_of or datetime.fromisoformat(snapshot.as_of))
    if evaluation['readiness'] not in ('ready_now', 'reasonable_stretch'):
        return {}
    return dict(familyId=chart.family, song_id=_count(chart.record, 'song_no'),
                action=action, actionability=evaluation)


def generate(snapshot):
    material = snapshot.context.get('crown', {})
    matches = all(material.get(k) == getattr(snapshot, k)
                  for k in ('publication', 'fingerprint', 'catalog_revision'))
    rows = material.get('rows', {}) if matches else {}
    pool, excluded = [], Counter()
    for chart in snapshot.charts:
        kind = next_crown(chart.record)
        if kind is None:
            excluded['complete_or_unknown_state'] += 1
            continue
        b4 = _verified_attempts(snapshot, chart, kind)
        row = rows.get(chart.chart_id, {})
        if row.get('kind') != kind:
            row = {}
        if not row and not b4:
            excluded['missing_dedicated_evidence'] += 1
            continue
        status, goal = LABELS[kind]
        if b4:
            readiness = b4['actionability']['readiness']
            reason = '近期已核验的多次游玩记录支持尝试这一皇冠。'
            summary = '近期记录已接近目标' if readiness == 'ready_now' else '近期有接近目标的记录'
            confidence = '高' if readiness == 'ready_now' else '中'
        else:
            readiness = None
            reason = f'现有{goal}评估结合个人能力和谱面要求，成绩记录中的差距为{row["gap"]}。'
            summary = '皇冠状态及判定记录支持练习'
            confidence = '中'
        evidence = EvidenceBundle(confidence, summary, dict(core=plain(row), readiness=readiness,
                b4ValidUntil=snapshot.as_of if b4 else None), b4)
        action = RecommendationAction('crown', chart.chart_id, kind, status, goal, reason, evidence,
                                      RecommendationLifecycle(FIELDS[kind], 1))
        rank = ({'ready_now': 0, 'reasonable_stretch': 1}.get(readiness, 2),
                -row.get('index', 0), row.get('primary', 0), row.get('secondary', 0), chart.chart_id)
        pool.append((rank, action))
    pool.sort(key=lambda item: item[0])
    return ModuleResult('crown', tuple(a for _, a in pool),
                        dict(excluded=dict(excluded), core_input_bound=matches,
                             eligible_by_kind=dict(Counter(a.kind for _, a in pool))))
