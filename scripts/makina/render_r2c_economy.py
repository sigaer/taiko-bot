"""Produce the two reviewer reports only from complete, reconciled synthetic runs."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests/makina'))

from lifecycle_r2c import EXTENDED, GOODS, PLAYERS, SELF_ONLY, choose, isolated, wardrobe_catalog
from simulate_wardrobe import OLD
from taiko_bot.makina.economy import load_rules
from taiko_bot.makina.release_calendar import STARTS

STYLES = dict(cheap='从便宜的买', outfit='先攒服装', theme='当季优先')


class Result:
    def __init__(self, root, name):
        self.name = name
        self.data = json.loads((root / (name + '.json')).read_text(encoding='utf-8'))
        self.checked = json.loads((root / (name + '.audit.json')).read_text(encoding='utf-8'))
        self.start = self.data['offset']
        self.weeks = self.data['weeks']
        self.timeline = self.data['timeline']
        self.history = self.checked['weeks']
        self.final = self.data['final']
        self.initial = self.data['checkpoints'].get('0', Counter())
        self.style = self.data['style']
        assert name == self.checked['name'] == self.data['name']
        assert self.weeks == (260 if name in EXTENDED else 156)
        assert len(self.timeline) == len(self.history) == self.start + self.weeks
        assert self.checked['coverage']['gaps'] == 0, (name, 'pending evidence')
        assert self.checked['ranks'] > 0
        assert sum(self.checked['proofs'].values()) == self.final['tables']['practice_event']
        assets = self.checked['assets']
        assert assets['rewards'] == self.final['tables']['reward']
        assert assets['purchases'] == self.final['bought'] and assets['gifts'] == self.final['gifts']
        self.baseline = self.total(156)
        for count in {52, 156, self.weeks}:
            total, snapshot = self.total(count), self.snapshot(count)
            additional = total['goals'] + total['extras']
            assert snapshot['sand'] == self.initial['sand'] + total['base_sand'] + additional
            assert snapshot['exp'] == self.initial['exp'] + total['base_exp'] + additional
        self.purchase(self.style, self.weeks)

    def snapshot(self, week):
        return self.data['checkpoints'][str(week)]

    def total(self, weeks):
        data = Counter()
        for row in self.history[self.start:self.start + weeks]:
            data.update(row)
        return data

    def first(self, field, value):
        if self.initial[field] >= value:
            return '已有'
        return next((n for n, row in enumerate(self.timeline[self.start:], 1) if row[field] >= value), '—')

    def purchase(self, style, stop):
        """Replay the actual earning stream. Late Publications arrive after that week's shop visit."""
        spent, owned, first = 0, set(), None
        for index, row in enumerate(self.timeline[:self.start + stop]):
            prior = self.timeline[index - 1]['sand'] if index else 0
            cash = prior if self.data['habit']['late'] else row['sand']
            if row['distinct']:
                while (item := choose(style, index, owned)) and cash - spent >= item.price:
                    spent += item.price
                    owned.add(item.id)
                    first = first or index + 1
            if style == self.style:
                assert spent == row['spent'] and len(owned) == row['bought'], (self.name, index, spent, owned)
        return first or '—', len(owned), spent, self.snapshot(stop)['sand'] - spent


def row(*values):
    return '| ' + ' | '.join(map(str, values)) + ' |'


def table(out, *headings):
    out.extend(('', row(*headings), row('---', *['---:'] * (len(headings) - 1))))


def balance(item, weeks):
    state = item.snapshot(weeks)
    return '/'.join(map(str, (state['sand'] - item.initial['sand'], state['spent'] - item.initial['spent'],
                              state['sand'] - state['spent'], state['bought'])))


def economy(players):
    all_weeks = [week for item in players.values() for week in item.history if week]
    maxima = {k: max(entry[k] for entry in all_weeks) for k in all_weeks[0]}
    total = Counter()
    for entry in all_weeks:
        extra = entry['extras'] + entry['goals']
        entry = dict(entry, full_exp=entry['base_exp'] + extra, full_sand=entry['base_sand'] + extra)
        total.update(entry)
    assets = Counter()
    for item in players.values():
        assets.update(item.checked['assets'])
    stocked = players['满级藏家']
    old, shelf = stocked.initial, wardrobe_catalog
    rules = load_rules()
    cost = sum(rules['exp_base'] + level * rules['exp_step'] for level in range(rules['level_cap'] - 1))
    assert rules['level_cap'] == 30 and cost == 8410
    total_price = sum(v.price for v in GOODS.values())
    assert len(GOODS) == 57 and total_price == 18960 and len(shelf.GIFTS) == 14
    assert all(theme.bundle.price == sum(p.price for p in theme.parts) for theme in shelf.THEMES)
    out = ['# MY MAKINA R2 第三轮 · 多年经济复算', '',
           f'18 类合成玩家，{len(all_weeks):,} 个实际练习周，含满级藏家积累期。逐周核对原生 Publication 产生的事实、'
           '名额、账本、购买和装备。每次兑换都真实经过商品报价与确认。输入描述和复跑命令见'
           '[长期模拟](r2-round3-longterm.md)。结果用于核验经济节奏，无法预测真实购买意愿或留存。', '',
           '## 额度与去重', '',
           '每周按不同谱面占用最多 12 个基础名额。到第 n 个名额时，累计基础成长为 ⌊100 × n / 12⌋。'
           f'成长达到 20、40、60、80、100 才领取相应的基础 EXP 和星砂。30 级所需累计 EXP 为 {cost:,}。'
           '额外的开场鼓点与连周同行分别为 5，'
           '三档齐鸣为 10，金色三重奏为 15。只有真实原目标能给出后两项或目标奖励。']
    table(out, '项目', '上限', '实测最高', '达到上限的周数')
    for field, name, cap in (('slots', '谱面名额', 12), ('growth', '基础成长', 100),
                             ('base_exp', '基础 EXP', 100), ('base_sand', '基础星砂', 80),
                             ('goals', '目标 EXP、星砂各', 100), ('extras', '周加成 EXP、星砂各', 35),
                             ('bond', '羁绊', 4)):
        out.append(row(name, cap, maxima[field], sum(r[field] == cap for r in all_weeks)))
    out += ['', f'共 {total["plays"]:,} 条游玩事实，按周去重后 {total["different"]:,} 张，'
            f'{total["slots"]:,} 张使用名额，{total["beyond"]:,} 张超额仍有事实。'
            f'另有 {total["multi"]:,} 条同周同谱的额外目标或升金记录。复算按谱面取最有价值的一项，'
            '跨周升金只记差额，周上限独立核对。', '',
            f'按实际入账时点核对 {assets["rewards"]:,} 行奖励、{assets["purchases"]:,} 次购买和'
            f' {assets["gifts"]:,} 件免费礼物。累计发放 {total["full_exp"]:,} EXP、'
            f'{total["full_sand"]:,} 星砂、{total["bond"]:,} 点羁绊。每周末次访问及期末档案与流水一致，'
            '购买没有透支，已解锁礼物的等级、来源和持有时间可逐项对应。', '',
            '## 同一口径比较前 156 周', '',
            '基础、目标和加成三列均为星砂。目标和加成的 EXP 与各自星砂相同。“同谱额外”是合并前多出的可计目标事实数。'
            '羁绊按归属周，在宽限期结束后统计。满级藏家从预先积累完成后起算。']
    table(out, '玩家', '基础 EXP', '基础砂', '目标砂', '加成砂', '三档周', '三金周', '同谱额外', '羁绊')
    for item in players.values():
        out.append(row(item.name, *(item.baseline[k] for k in (
            'base_exp', 'base_sand', 'goals', 'extras', 'levels', 'golds', 'multi', 'bond'))))
    out += ['', '## 专练与多方向的羁绊', '',
            '前 156 周逐周比较。每周练到 1、3、6 张不同谱面各得 1 点。达到三种方向或完成'
            '从签发起至少相隔 30 天的原目标时再加 1 点，两条路径不叠加。将这项合计与原规则的保底'
            '（占用名额的行为类别数减一）取较高值，每周最多 4 点。下表只列实际多得的点数，'
            '同时满足两条路径时归入多方向。新 PB、皇冠等可信变化也算方向，同一张谱可以有多个方向。']
    table(out, '玩家', '三种以上方向周', '长期达成周', '多方向多得', '只靠长期多得', '满 4 点周', '累计羁绊')
    for name in ('同谱专练', '长期卡关', '长期无PB', '单一方向', '综合练习', '纯自主', '自主为主'):
        item = players[name]
        history = item.history[item.start:item.start + 156]
        out.append(row(name, sum(r.get('directions', 0) >= 3 for r in history), item.baseline['long'],
                       item.baseline['varied_bonus'], item.baseline['challenge_bonus'],
                       sum(r.get('bond') == 4 for r in history), item.baseline['bond']))
    out += ['', '单一方向样本偏好复合练习，仍可能同时刷新个人最佳、产生其他方向或完成先前保留的正式目标。'
            '长期无 PB 样本只增加真实游玩次数和已有的通关次数，没有推荐目标，每周靠不同谱面持续获得 3 点。'
            '这些玩家每周选曲数量不同，比较可检验奖励路径，无法把全部差距归因于练习偏好。']
    out += ['', '## 实际累计收支', '',
            f'原有付费称号 {len(OLD)} 件共 {sum(t.price for t in OLD):,}，常驻装扮 {len(shelf.PERMANENT)} 件'
            f'共 {sum(t.price for t in shelf.PERMANENT):,}，五季套装依次为 '
            + '、'.join(f'{theme.bundle.price:,}' for theme in shelf.THEMES) + '。'
            f'合计 {len(GOODS)} 件、{total_price:,} 星砂，免费成长与羁绊礼物 {len(shelf.GIFTS)} 件另计。'
            '本轮未改定价。所有套装价格均等于单件原价之和。', '',
            f'每格为 **期内收入 / 期内消费 / 期末可用余额 / 期末持有付费件数**。'
            f'满级藏家在前置的 {stocked.start} 周中已真实买到 {old["bought"]} 件，'
            f'带入 {old["sand"] - old["spent"]:,} 星砂，其余账户从零开始。'
            '最后一列统计全程在相应季度结束后才买到的主题单件。']
    table(out, '玩家', '实际偏好', '52 周', '156 周', '260 周', '过季购入')
    for item in players.values():
        out.append(row(item.name, STYLES[item.style], balance(item, 52), balance(item, 156),
                       balance(item, 260) if item.weeks == 260 else '—', item.checked['after_season']))
    out += ['', '## 同样收入下的选购差异', '',
            '用每周实收星砂复算三种选购顺序。跳过未访问周，在真实购买时点筹足就买，实际采用的那一列逐周对账。'
            '其他列是替代选择的计算结果。每格表示首购周 / 156 周持有件数 / 已消费 / 余额。']
    table(out, '玩家', *STYLES.values())
    chosen = ('低频', '同谱专练', '长期卡关', '几十条成绩', '纯自主', '自主为主', '长期无PB', '综合练习', '高频')
    for name in chosen:
        out.append(row(name, *('/'.join(map(str, players[name].purchase(style, 156))) for style in STYLES)))
    out += ['', '## 从零只攒一件要多久', '',
            '按每周实际到账记录给出首次攒够的周数。这里假设之前没有其他支出。破折号表示截至观察终点仍未攒够。']
    prices = (30, 120, 800, wardrobe_catalog.THEMES[0].bundle.price, total_price)
    table(out, '玩家', '称号 30', '配色 120', '服装 800', '第 1 季 2,040', '全部 18,960')
    for name in chosen:
        out.append(row(name, *(players[name].first('sand', n) for n in prices)))
    high, pure, low = (players[k] for k in ('高频', '纯自主', '低频'))
    one = players['同谱专练']
    out += ['', '## 发布判断', '',
            f'- 低频样本首购在第 {low.first("bought", 1)} 周，首次得到免费礼物在第 {low.first("gifts", 1)} 周。'
            f'观察 260 周后为 {low.final["level"]} 级。每周只练一两张谱时，最多有 16 点基础成长，'
            '单靠基础分档领不到 EXP 和星砂。开场与连周仍正常提供收入，商店宜继续展示低价首件。',
            f'- 同一张谱每周练三次，260 周确认 {one.total(260)["plays"]:,} 次新游玩，只占用 {one.total(260)["slots"]} 个名额。'
            f'每周获得 8 点基础成长，累计收到 {one.final["sand"]:,} 星砂，全部来自开场和连周加成。',
            f'- 高频样本第 {high.first("bought", 57)} 周买齐，纯自主第 {pure.first("bought", 57)} 周买齐。'
            f'高频第 260 周结余 {high.final["sand"] - high.final["spent"]:,}。'
            '高频玩家在数年内会遇到商品耗尽，后续内容排期值得观察。保持五季常驻和原曲线，余额不清零。',
            f'- 满级藏家停止索取新推荐后仍可能完成旧的有效目标。其后 156 周获得目标星砂 {stocked.baseline["goals"]:,}，'
            f'基础与加成星砂合计 {stocked.baseline["base_sand"] + stocked.baseline["extras"]:,}。'
            '旧权益、已购物品和未花余额持续保留。未加入签到、连续出勤门槛或过期机制。']
    return out


def longterm(players):
    cohorts = list(players.values())
    total_weeks = sum(item.weeks for item in cohorts)
    facts = sum(item.final['tables']['practice_event'] for item in cohorts)
    commands = sum(sum(item.final['commands'].values()) for item in cohorts)
    stocked = players['满级藏家']
    proofs = Counter()
    for item in cohorts:
        proofs.update(item.checked['proofs'])
    out = ['# MY MAKINA R2 第三轮 · 练习与内容生命周期', '',
           f'复用上轮 10 类习惯，补充 8 类。正式观察 {total_weeks:,} 个账号周，'
           f'满级藏家另有 {stocked.start} 周真实积累。合计 {facts:,} 条实际结算事实、{commands:,} 次模拟命令。'
           '结果描述程序行为，不能外推为真实留存。金额对账、消费偏好及库存压力见'
           '[经济复算](r2-round3-economy.md)。各批版本与同谱重新入列的回测见'
           '[多年存档复查](r2-round3-goals.md#多年存档复查)。', '',
           '## 实验输入', '',
           f'统一从候选日 {STARTS} 开始。每个账号在独立临时目录使用合成国服成绩、原生 Publication、'
           '真实推荐送达与文本处理器、内置成长账本和确认回执，传输只在本机模拟。'
           '固定随机种子 7，谱面评级线取 Core 对极线 1,000,000 分的定义，5 为金雅，6 为粉雅。'
           '推荐内容按原有十类练习习惯构造，模型判词有一周有效期。这些输入只用于观察节奏。', '',
           '“每次上限”是一次练习最多选几张谱，沿用的选曲脚本在目标不足时会少选。周日为 7。'
           '长期无 PB 只增加游玩与通关次数，同谱专练固定一张，低记录保留 34 行，'
           '全连全良老玩家在起点已有 130 张全连，其中 50 张全良。']
    table(out, '玩家', '初始已玩/行数', '周几', '每次上限', '选曲', '观察周数')
    for item in cohorts:
        data, habit = item.data, item.data['habit']
        policy = ('纯自主' if item.name in SELF_ONLY else '每 4 周一次推荐' if item.name == '自主为主'
                  else '保留旧目标，改为自主' if item.start else '每周一批，兼练自选')
        out.append(row(item.name, f'{data["original"]["played"]}/{data["original"]["rows"]}',
                       '、'.join(str(n + 1) for n in habit['sessions']), habit['charts'], policy, item.weeks))
    out += ['', '回归样本第 11 至 26 周没有练习或访问，延迟同步样本在下周一才一起发布上周多次练习。'
            '满级藏家先按每周两次、每次至多九张的方式接收推荐并储蓄，达到等级 30、羁绊 10 且至少持有 55 件付费商品后'
            '才进入表中的观察阶段。', '',
            '## 前 156 周的练习与归属', '',
            '“事实”是可独立证明的新游玩，延迟合并多次成绩时无需等同于尝试次数。不同谱面按周去重，'
            '自主列是其中至少有一次自主证据的数量，按新游玩是否由自主练习路径记录统计，无法推断玩家意图。'
            '例如藏家未再索取新歌单，历史有效目标仍可继续。两条路径同周同谱只占一次。'
            '“原目标”只列可计奖的普通或升金事实。']
    table(out, '玩家', '尝试', '事实', '不同谱面', '自主', '已占名额', '超额保留', 'PB', '原目标')
    for item in cohorts:
        out.append(row(item.name, item.snapshot(156)['stages'] - item.initial['stages'],
                       *(item.baseline[k] for k in ('plays', 'different', 'own', 'slots', 'beyond', 'pb', 'completed'))))
    late = players['延迟同步'].checked['unplaced']
    labels = {'goal': '普通目标', 'growth-pb': '刷新最佳', 'growth-flag': '新评价', 'growth-crown': '新皇冠',
              'gold': '升金'}
    assert all(not item.checked['unplaced'] for item in cohorts if item.name != '延迟同步')
    beyond = [item for item in cohorts if item.checked['beyond']['achievements'] or item.checked['beyond']['cards']]
    pure = players['纯自主'].checked['beyond']
    whole, limited = pure['achievements']['score_100']
    out += ['', f'延迟同步全程另有 {sum(late.values()):,} 条变化无法唯一确定归属周（'
            + '，'.join(f'{labels[k]} {v}' for k, v in sorted(late.items()))
            + '）。永久事实保留，未以同步时间定位或发放周奖励。', '',
            '## 第 12 张之后', '',
            '对超出名额的不同谱面，逐项匹配原始练习证据和回忆卡中保留的身份标记。下表只统计能直接对应的卡，'
            '不含多首汇总或没有对应标记的单曲进度。再按解锁时的最后一条证据，复算新谱、重练和成绩提升成就。'
            '“依赖超额记录的解锁”指删去这些谱面当周的记录后，当时达不到相应门槛的成就。藏家含积累期。']
    table(out, '玩家', '超额不同谱面', '能对应的回忆卡', '依赖超额记录的解锁')
    for item in beyond:
        shown = item.checked['beyond']
        out.append(row(item.name, sum(w.get('beyond', 0) for w in item.history),
                       sum(shown['cards'].values()), len(shown['achievements'])))
    out += ['', f'纯自主样本解锁 100 张谱面成绩提升时，能查到 {whole} 张不同谱面。'
            f'只看消耗名额的谱面会少算到 {limited} 张。'
            '超额练习保留成就和回忆，未额外发放基础奖励。', '',
            '## 实际访问时的解锁节奏', '',
            '按脚本访问后的档案读数，表内为首次观察到相应状态的周数。周末的羁绊仍需经过宽限期。'
            '称呼开放时才主动设置测试称呼。破折号表示观察期内未达到。']
    table(out, '玩家', '升到 2 级', '首件成长或羁绊礼物', '设置称呼', '首购', '满级', '羁绊满级', '购齐')
    for item in cohorts:
        nick = '已有' if item.initial['nickname'] else next(
            (n for n, line in enumerate(item.timeline[item.start:], 1) if line['nickname']), '—')
        out.append(row(item.name, item.first('level', 2), item.first('gifts', 1), nick, item.first('bought', 1),
                       item.first('level', 30), item.first('bond_level', 10), item.first('bought', 57)))
    out += ['', '## 合成账号存档与内容变化', '',
            '左侧为第 52、156 周访问时的个人回忆数。其余为最后一次结算后的实际总量，藏家包含积累期。'
            '周信组合按替换后的开头与结尾成对比较，等级和羁绊读自真实档案。'
            '52 周只有 364 天，周年按首次可证日期计算，末次练习后额外经过 6 天关闭宽限期。'
            '没有强行把 260 周样本算成已过五个周年。']
    table(out, '玩家', '个人回忆 52→156→终点', '更新过的卡', '固定回忆', '成就', '周信/月报/季度/周年',
          '不同周信组合', '等级/羁绊')
    for item in cohorts:
        final, coverage = item.final, item.checked['coverage']
        cards = [state['tables']['personal_memory'] for state in (item.snapshot(52), item.snapshot(156), final)]
        out.append(row(item.name, '→'.join(map(str, cards)), coverage['revised'], final['tables']['growth_memory'],
                       final['tables']['achievement_unlock'], '/'.join(str(final['reviews'].get(kind, 0))
                       for kind in ('week', 'month', 'season', 'year')), coverage['word_pairs'],
                       f'{final["level"]}/{final["bond_level"]}'))
    one, no_pb = players['同谱专练'], players['长期无PB']
    out += ['', f'- 同谱专练 260 周有 {one.final["tables"]["personal_memory"]} 张个人回忆。'
            f'最后一次新增或更新在第 {one.checked["coverage"]["last_card_week"]} 周。'
            '没有新突破时，信件与周期章节仍继续，单曲回忆不会每次重复生成。', '',
            f'- 长期无 PB 的玩家 260 周共获得 {no_pb.final["bond"]} 点羁绊。'
            f'个人回忆中有 {no_pb.checked["memories"].get("reunion", 0)} 次回访，'
            '没有虚构个人最佳、评价和皇冠突破。达到上限后的称呼按玩家选择保留。', '',
            '## 长期体量与核验', '',
            '合成 SQLite 成长库，单位 MiB。包含索引、回执及派生记录，未包括另行管理的权威成绩对象。'
            '反映该输入下持久化规模，不能换算为生产 PostgreSQL 的实际时延或空间。']
    table(out, '玩家', '52 周', '156 周', '终点', '最终目标数', '练习与成长事实', '奖励行', '终点周数')
    for item in cohorts:
        sizes = [f'{record["db_bytes"] / 2 ** 20:.1f}' for record in (item.snapshot(52), item.snapshot(156), item.final)]
        out.append(row(item.name, *sizes, *(item.final['tables'][key] for key in
                                            ('practice_target', 'practice_event', 'reward')), len(item.timeline)))
    out += ['', f'终态逐条复验 {facts:,} 条历史事实。其中 {proofs["alias"]:,} 条自动生成的出勤记录只校验与真实游玩'
            f'对应的前后观察，未计目标奖励。其余按完整证据链复核，包括 {proofs["gold"]:,} 次由普通升金。'
            '重新收到同谱推荐后，先前的游玩和突破仍可核验。终态没有待补的证据缺口。', '',
            '逐账号执行 SQLite 快速检查及外键检查，独立重算每周名额、成长、分档、按谱面合并的目标与补差、'
            '四项加成和羁绊。用原始全量计算对照增量成就，并从头重建每个不同谱面和周集合。'
            f'另复算 {sum(item.checked["ranks"] for item in cohorts):,} 项固定回忆的谱面、可证时间或到账时点，'
            '包括首次、累计、练习天数和等级解锁。'
            '按游玩时间逐份复核所有周信、月报、季度与周年的不同谱面数，检查已结束的季度与周年集合。'
            '最终重复结算不新增资产或改变永久事实。', '',
            '## 最后一次按事实复算', '',
            '曾经有两类差异。探索推荐自带的出勤动作可能把同一次初见再计作回练。'
            '现在从实际游玩判方向，真正已玩过的谱面仍可同时完成专项和回练。'
            '第二类发生在延迟同步样本。第 45 周普通达成完整落在当周，金合格证据跨过周一。'
            '沿用金合格时间会漏掉长期挑战，第 79 周还会少给 1 点羁绊。'
            '已用原始送达时刻和达成区间独立核算，普通达成、长期挑战和金合格分别判断。', '',
            '沿用不涉及探索推荐的 8 个终态，重建另外 10 个账号，修复跨周归属后再次重建延迟同步账号。'
            '全部 18 个账号重新通过逐周核算。前文与[经济表](r2-round3-economy.md)采用此批读数。'
            '早先的审查记录保留当时的数值，便于比较差异。', '',
            '## 复跑', '',
            '在仓库根目录使用项目验证解释器。仅使用临时路径，输出为各账号的时间线、临时合成 SQLite 终态和只读核对摘要。'
            '可用 `--players 纯自主,同谱专练` 定向运行。完整报告需要所有账号通过。', '',
            '```sh',
            'unset TAIKO_DA2_RUN_ID TAIKO_DA2_MODE TAIKO_CENTER_ROOT TAIKO_USERDATA_DIR TAIKO_R21_STATE TAIKO_MAKINA_STATE',
            'export QA_RUN_TMPDIR="$(mktemp -d /tmp/makina-sim.XXXXXXXX)"',
            'export QA_EVIDENCE_DIR="$(mktemp -d /tmp/makina-audit.XXXXXXXX)"',
            'export TMPDIR="$QA_RUN_TMPDIR"',
            'python -I -B tests/makina/lifecycle_r2c.py',
            'python -I -B tests/makina/lifecycle_r2c_audit.py',
            'python -I -B scripts/makina/render_r2c_economy.py longterm > "$QA_EVIDENCE_DIR/longterm.md"',
            'python -I -B scripts/makina/render_r2c_economy.py economy > "$QA_EVIDENCE_DIR/economy.md"',
            '```', '', '报告复核后即可清理这两个临时目录，无需保存验证库。']
    return out


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('report', choices=('economy', 'longterm'))
    args = parser.parse_args()
    _, directory = isolated()
    results = {name: Result(directory, name) for name in PLAYERS}
    print('\n'.join((economy if args.report == 'economy' else longterm)(results)))
