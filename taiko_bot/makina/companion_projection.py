"""Translate verified moments and frozen goals into player-safe, image-sized facts."""
from datetime import datetime

from taiko_bot import goal_levels
from . import goal_shortlist
from .presentation.models import CompanionDisplay, ExtraDisplay, GoalDisplay, MomentDisplay
from .reward_weeks import SHANGHAI, week_start

CROWNS = dict(clear='通关', full_combo='全连', dondaful_combo='全良')
CROWN_GOLD = dict(clear='通关并取得金雅以上，或全良', full_combo='全连并取得紫雅以上，或全良',
                  dondaful_combo='全良即得')
SUGGESTIONS = ('查看适用目标', 'makina 适用目标')
EXPERIENCES = ('共同经历', 'makina 共同经历')
RECOMMEND = ('查看推荐', '推荐歌曲')
WARMUP = ('选首热身', 'makina 聊聊 热身')
SELF_PRACTICE = ('自主练习', 'makina 自主练习')


def extra(bonus, key, name, condition, amount):
    paid = key in bonus['extras']
    if key == 'two_weeks':
        condition = '连续两周有练习'
    if key == 'three_golds':
        condition = '三张不同谱面拿到金合格'
    progress = bonus.get('progress')
    if not progress:
        return ExtraDisplay(name, condition, amount, paid)
    if progress.get('incomplete') and key in ('three_levels', 'three_golds'):
        return ExtraDisplay(name, condition, amount, paid, '3/3' if paid else '—',
                            '已获得' if paid else '进度暂时无法核实')
    missing = [goal_levels.LABELS[v] for v in goal_levels.LEVELS if v not in progress['levels']]
    gold = min(3, len(progress['gold']))
    value, hint = {
        'first_play': (f"{int(progress['played'])}/1", '本周首次有效练习'),
        'two_weeks': (f"{int(progress['prior']) + int(progress['played'])}/2",
                      '上周已有记录，本周再练一张' if progress['prior'] else
                      '上周暂无记录，本周已有练习' if progress['played'] else '两周各练一张'),
        'three_levels': (f"{len(progress['levels'])}/3", '还差' + '、'.join(missing) + '档' if missing else ''),
        'three_golds': (f'{gold}/3', '还差一张不同谱面的金合格' if gold == 2 else
                        f'还差 {3-gold} 张不同谱面的金合格' if gold < 3 else ''),
    }[key]
    if paid:
        hint = '已获得'
    elif key in progress['reached']:
        hint = '条件已达成，尚未入账'
    return ExtraDisplay(name, condition, amount, paid, value, hint)


def _score_line(line, gap):
    return f'{line:,} 分' + (f' · 还差 {gap:,} 分' if gap else '')


def _focus(choice, choices):
    """Name the concrete next step. The gold condition on a card is independent of its suitability."""
    if choice.stalled:
        return ('长期挑战 · ' if choice.distant else '') + '最近没有新的突破，换一首也好。'
    if choice.distant:
        return (f'长期挑战 · 比起点高了 {choice.rise:,} 分，离目标还有一段距离。'
                if choice.rise else '长期挑战 · 目标还远，想练时再放进清单。')
    if choice.near and choice.passed:
        return '离金合格线很近'
    if choice.near:
        hint = '普通目标就在前面'
        if choices and choice.ordinary_gap == min(
                (item.ordinary_gap for item in choices if item.daily and item.ordinary_gap), default=None):
            hint = '这批候选里，普通目标的分差最小'
        if choice.gold_reach >= goal_shortlist.LONG:
            hint += ' · 金合格还远'
        return hint
    if choice.passed:
        return '金合格还有一段距离' if choice.gold_gap else '普通目标已经完成，可再试试金合格'
    if choice.gold_reach in (goal_shortlist.LONG, goal_shortlist.FAR):
        return '可以先看普通目标 · 金合格还远'
    return ''


def _goal(choice, catalog, badges, directions, choices=()):
    spec = choice.spec
    action = spec['action']
    level = goal_levels.LABELS[choice.level]
    kind = action['kind']
    module = action['module']
    reading = ''
    if spec['category'] == 'discovery':
        ordinary, gold = '首次游玩这张谱面', CROWN_GOLD['clear']
    elif module == 'pb':
        reading = f'当前最佳 {choice.score:,} 分'
        ordinary = _score_line(action['target'], choice.ordinary_gap)
        gold = _score_line(choice.gold_line, choice.gold_gap)
    elif module == 'flag':
        badge = badges[action['lifecycle']['threshold']]
        reading = f"当前{badges.get(choice.reading, '无徽章')} · 最佳 {choice.score:,} 分"
        ordinary = f'达到{badge}以上'
        gold = f'{badge}以上，且达到 {_score_line(choice.gold_line, choice.gold_gap)}'
        if not choice.gold_gap:
            gold = f'分数线已到，还需{badge}以上'
    elif module == 'crown':
        reading = '当前皇冠 · ' + ('无皇冠', '通关', '全连', '全良')[choice.reading]
        ordinary = '获得' + CROWNS[kind] + '皇冠'
        gold = CROWN_GOLD[kind]
    else:
        ordinary = f"{directions.get(kind, '')}专项 · 游玩一次"
        if choice.score:
            reading = f'当前最佳 {choice.score:,} 分'
            gold = '练习时刷新当前最佳'
        else:
            gold = '这次练习取得金雅以上'
    if choice.passed:
        ordinary += ' · 已达成'
    benefit = ('' if not choice.daily else '金合格可同时补齐两项周加成' if choice.adds_level and choice.adds_gold else
               '金合格可补齐第三张不同谱面' if choice.adds_gold else
               f'升为金合格可补齐{level}档' if choice.adds_level and choice.passed else
               f'可补齐{level}档' if choice.adds_level else '')
    return GoalDisplay(catalog[choice.chart], level, reading, '普通目标 · ' + ordinary,
                       '金合格 · ' + gold, benefit, choice.number, _focus(choice, choices))


def _date(stamp):
    return datetime.fromtimestamp(stamp, SHANGHAI).strftime('%Y.%m.%d')


def _when(item, show_clock=False):
    if item.occurred_at:
        if show_clock:
            return datetime.fromtimestamp(item.occurred_at, SHANGHAI).strftime('%Y.%m.%d %H:%M')
        return _date(item.occurred_at)
    if item.interval_start and item.interval_end:
        dates = tuple(dict.fromkeys(map(_date, (item.interval_start, item.interval_end))))
        return '这段时间 · ' + ' 至 '.join(dates)
    return '已核实达标 · 日期未确定' if item.target_id else '已核实练习 · 日期未确定'


def _record(item, catalog, *, show_clock=False, preceding=None):
    if item.pending_history:
        known = f'这张谱至少 {item.recorded_weeks} 周有记录' if item.recorded_weeks > 1 else ''
        return MomentDisplay(catalog[item.chart], '记录待核实', '等成绩记录补全，再确认这次练习和日期。', known, '')
    parts = []
    if item.self_chosen:
        parts.append('自主练习')
    if item.first_play:
        parts.append('初次游玩')
    if item.crown:
        parts.append('获得' + CROWNS[item.crown] + '皇冠')
    if (item.gold or item.goal) and not item.standing_only:
        label = goal_levels.LABELS[item.level] + '目标'
        parts.append(label + (' · 金合格' if item.gold else '达成'))
    if item.pb_delta:
        parts.append(f'个人最佳 {item.pb_before:,} → {item.pb_after:,} 分')
    detail = []
    if item.long_days:
        goal = CROWNS.get(item.goal_kind, '') + '目标'
        detail.append(f'从收到{goal}到达成，至少隔了 {item.long_days} 天')
    if item.progress_target_id and item.gap and item.previous_gap is not None:
        detail.append(f'同一普通目标的分差从 {item.previous_gap:,} 缩到 {item.gap:,} 分')
    if item.recorded_weeks > 1:
        detail.append(f'这张谱至少 {item.recorded_weeks} 周有记录')
    attribution = ''
    if item.standing_only:
        grade = '金合格' if item.gold else '达成'
        attribution = f'另据成绩，目标{grade}，未归入特定奖励周'
    elif item.goal and item.gold and item.goal_week and not item.gold_week:
        attribution = '普通达成已计入奖励周，金合格周还不能确定'
    elif item.target_id and item.goal_week is None:
        attribution = '目标未归入特定奖励周'
    elif item.play_week and item.reward_week is None:
        attribution = '能确认最后一次游玩在哪周，突破发生在哪周还不确定'
    elif item.self_chosen and item.play_week is None:
        attribution = '练习周无法确定，这次只留下成长记录'
    if attribution:
        detail.append(attribution)
    when = _when(item, show_clock)
    summary_date = _when(item) if show_clock and item.plain_practice else ''
    if summary_date and item.play_week is None:
        summary_date += ' · 练习周未确定'
    assigned = item.goal_week if item.target_id else item.play_week
    if assigned and assigned < week_start(item.observed_at):
        when += ' · 后来补上的记录'
        if summary_date:
            summary_date += ' · 补记'
    # A score comparison already says "new best". Don't restate that badge
    # identically on every row of a busy player's timeline.
    labels = item.labels - {'再次超越'} if item.pb_delta else item.labels
    # A six-month span is not an absence. The separate reunion keepsake
    # requires consecutive observations and performs a stricter check.
    if '久别重逢' in labels:
        labels = (labels - {'久别重逢'}) | {'至少半年前也练过'}
    result = ' · '.join(parts) or '记下一次练习'
    if not show_clock and attribution:
        result += '\n' + attribution
    # Compare the verified chart (including course) inside this account's
    # projection. Equal display names are insufficient, even at equal stars.
    follows = bool(summary_date and preceding and preceding.plain_practice
                   and preceding.chart == item.chart and preceding.self_chosen == item.self_chosen)
    return MomentDisplay(catalog[item.chart], when, result, '。'.join(detail), ' · '.join(sorted(labels)),
                         continues=follows, summary_date=summary_date, recorded_weeks=item.recorded_weeks,
                         self_chosen=item.self_chosen)


def _fact(moment, reaction):
    if moment.scene == 'legacy':
        prefix = '至少 ' if moment.facts['lower'] else ''
        return f"履历起点 · {prefix}{moment.facts['charts']:,} 张谱面已有成绩"
    if moment.scene == 'return' and moment.facts.get('old_target'):
        return f"距上次打开 {moment.facts['days']} 天"
    if moment.scene == 'anniversary':
        if moment.facts.get('from_record'):
            return f"从最早的记录算起，今天满 {moment.facts['years']} 周年"
        return f"距最早一次访问记录 {moment.facts['years']} 周年"
    if moment.record and moment.record.long_days and f'{moment.record.long_days} 天' not in reaction:
        return f'从收到目标到达成，至少隔了 {moment.record.long_days} 天'
    return ''


def _primary(info, page, goals, update):
    topic = info['topic']
    own = info.get('self_practice')
    if page == 'home':
        from .presentation.companion import home_step
        return home_step(info, goals, update)
    if page == 'experiences':
        if not info['records']:
            return (SELF_PRACTICE if own else RECOMMEND), ''
        return ('查看回忆', 'makina 回忆'), '从回忆里翻看固定纪念册。'
    if page == 'chat':
        if topic == '休息':
            return None, ''
        if topic == '回忆' and info['records']:
            return EXPERIENCES, '翻到最近记下的几页'
        if topic != '热身':
            return WARMUP, '也可以选「歇一会儿」或「聊聊回忆」。'
    if not update:
        return ('查看帮助', 'makina 帮助'), '当前来源无法核实新练习。请切到已绑定的广场或 Hiroba 账号。'
    if info.get('pending_history') and not goals and not info.get('quick_play'):
        return EXPERIENCES, ''
    if not info['has_scores']:
        if own:
            return ('更新成绩', update), '先更新成绩记下起点。以后练喜欢的歌也能成长，想找目标可以发「推荐歌曲」。'
        return ('更新成绩', update), '先更新成绩，再发「推荐歌曲」挑第一首。'
    if own and page == 'settle' and (quick := info.get('quick_play')):
        if quick == 'listed':
            return ('查看练习清单', 'makina 清单'), '这张谱已经在清单里，可以看看加入后有什么变化。'
        if quick == 'full':
            return ('整理练习清单', 'makina 清单'), '清单已经满了。想留这张谱的话，先移出一项吧。'
        return ('放进练习清单', f'makina 加入清单 自主 {quick}'), '加入清单只记下练习计划，不会新增推荐目标。'
    far = info.get('reason') == 'far'
    if info.get('reason') == 'rest':
        return (SELF_PRACTICE if own else RECOMMEND), '这几首可以先歇一歇。想继续时，「makina 适用目标」里还找得到。'
    if far and page == 'suggestions':
        return (SELF_PRACTICE if own else RECOMMEND), '加入清单会保留原来的目标。想换歌可以发「推荐歌曲 换一批」。'
    if topic == '热身' and not goals:
        return (SELF_PRACTICE if own else RECOMMEND), '暂时没有适合热身的目标。挑首自己熟悉的歌就好。'
    if far and not goals:
        if own:
            return SELF_PRACTICE, '先练喜欢的歌就好。长期挑战放在「makina 适用目标」里，想练时再看。'
        return SUGGESTIONS, '这些目标还远，先挑首喜欢的歌也好。想换个目标可以发「推荐歌曲 换一批」。'
    if not goals:
        if own:
            if info.get('practised'):
                return SELF_PRACTICE, f'练喜欢的歌也能成长。玩完发「{update}」就好。'
            if page == 'settle' and info.get('reason') == 'new':
                return ('自主练习后更新', update), '练喜欢的歌也能成长。打完更新成绩，再发「makina 结算」。想挑个目标就发「推荐歌曲」。'
            return SELF_PRACTICE, f'练喜欢的歌也能成长。玩完发「{update}」，想多一个目标再看推荐。'
        if info.get('reason') == 'basic':
            return RECOMMEND, f'这批有基础练习。练完发「{update}」更新成绩，想换歌可以发「推荐歌曲 换一批」。'
        if info.get('reason') == 'new':
            return RECOMMEND, f'先挑一首去打，打完发「{update}」更新成绩，想找目标再看看推荐。'
        return RECOMMEND, f'暂时没有合适的目标。发「推荐歌曲 换一批」，或发「{update}」更新成绩再看看。'
    if page == 'suggestions' or topic == '热身':
        return ('游玩后更新成绩', update), f'游玩后先发「{update}」，再发「makina 结算」。'
    if own:
        return SUGGESTIONS, f'练喜欢的歌也能成长，推荐目标另有奖励。练完发「{update}」再发「makina 结算」。'
    return SUGGESTIONS, f'练完发「{update}」更新成绩，再发「makina 结算」。'


def reward_line(new, verified_growth=None):
    progress = f'本周阶段进度 {verified_growth}/100' if verified_growth is not None else ''
    if not new:
        return progress
    totals = [f"{name} +{new[key]}" for key, name in (('exp', '经验'), ('sand', '星砂'), ('bond', '羁绊'))
              if new[key]]
    line = '本次入账' + ('（含补记）' if new['late'] else '') + (' · ' + ' · '.join(totals) if totals else '')
    detail = [(name, new[key]) for key, name in (('goal', '目标奖励'), ('extra', '周加成')) if new[key]]
    if new['tier_exp'] or new['tier_sand']:
        if new['tier_exp'] == new['tier_sand']:
            detail.insert(0, ('阶段奖励', new['tier_exp']))
        else:
            line += f"\n阶段奖励 · 经验 +{new['tier_exp']} · 星砂 +{new['tier_sand']}"
    if len(detail) == 1 and not new['bond'] and new['exp'] == new['sand'] == detail[0][1]:
        line += '（' + detail[0][0] + '）'
    elif detail:
        line += '\n' + '、'.join(f'{name}各 +{amount}' for name, amount in detail)
    if progress:
        return line + '\n' + progress if totals else progress
    if new.get('growth'):
        line += ('\n' if totals else ' · ') + f"基础成长 +{new['growth']}"
    return line


def project(info, page, catalog, badges, directions):
    if not info:
        return None
    moment = info.get('moment')
    group = info['choices'] if page == 'suggestions' and len(info['choices']) > 1 else ()
    goals = tuple(_goal(item, catalog, badges, directions, group) for item in info['choices'])
    if page != 'suggestions':
        goals = goals[:1]
    rows = info['records'] if page == 'experiences' else ()
    records = tuple(_record(item, catalog, show_clock=True, preceding=rows[i - 1] if i else None)
                    for i, item in enumerate(rows))
    current = _record(moment.record, catalog) if moment and moment.record else None
    update = {'hiroba': '更新hiroba', 'wahlap': 'taikoupdate'}.get(info['source'], '')
    action, instruction = _primary(info, page, goals, update)
    title = {'home': '真希奈', 'chat': '和真希奈聊聊', 'settle': '练习进度',
             'suggestions': '适用目标', 'experiences': '共同经历'}[page]
    same = bool(current and goals and moment.record.chart == info['choices'][0].chart)
    return CompanionDisplay(title, _fact(moment, info.get('reaction') or '') if moment else '', info.get('reaction', ''),
                            action, instruction, goals, records, current, info['topic'] or '', update,
                            reward_line(info.get('credits'), info.get('verified_growth')), same,
                            self_only=bool(info.get('self_practice') and info.get('reason') == 'new'),
                            unread=bool(info.get('unread')), pending_history=bool(info.get('pending_history')))
