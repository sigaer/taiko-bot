"""The single vocabulary for Makina text, feedback and button labels."""
from taiko_bot.goal_levels import GOLD as GOLD, LABELS as LEVELS  # noqa: F401 - public display vocabulary
from ..reason_codes import NoticeCode, ReasonCode
from ..release_calendar import STARTS

# The stored preference keeps its name; players see the same three words as on the goals.
INTENSITIES = {'均衡': '适当'}
TRACKS = {'replay': '回访练习', 'discovery': '新谱探索', 'score_growth': '成绩提升',
          'specialist': '专项练习', 'crown': '皇冠挑战', 'commission': '本周委托'}
STATUS = {'offered': '待游玩', 'accepted': '已固定', 'completed': '已完成',
          'abandoned': '已放下', 'invalid': '暂时无法继续', 'replaced': '已换上新练习', 'expired': '本周已结束'}
STAGES = ('初次出发', '渐入节奏', '稳步前行', '默契相伴', '闪耀一周')
DIFFICULTIES = {1: '简单谱', 2: '普通谱', 3: '困难谱', 4: '鬼谱', 5: '里谱'}
PAGES = {'履历': 'legacy', '履历详情': 'legacy_detail', '履历成就': 'legacy_milestones',
         '共同成长': 'journey', '回忆': 'memories', '回忆详情': 'memory_detail', '成就主题': 'theme',
         '试戴': 'equip_prompt', '准备卸下': 'unequip_prompt', '成就': 'achievements', '成就详情': 'achievement_detail', '商店': 'shop', '商品': 'product',
         '兑换': 'purchase_result', '确认兑换': 'purchase_result', '背包': 'inventory', '称号': 'titles',
         '装备': 'wear_result', '卸下称号': 'wear_result', '偏好': 'preferences', '方向': 'focus', '强度': 'intensity', '主页': 'home', '成长': 'growth', '羁绊': 'bond', '周计划': 'week', '状态': 'week',
         '历史练习': 'archived_practices', '本周练习记录': 'week_records',
         '任务': 'practices', '委托': 'commissions', '聊聊': 'chat', '适用目标': 'suggestions', '共同经历': 'experiences',
         '结算': 'settle', '奖励': 'rewards', '历史': 'history'}
FEEDBACK = {
    ReasonCode.NONE: '',
    ReasonCode.SOURCE_INTERVAL_INVALID: '暂时无法确认这次游玩，请稍后更新成绩再试。',
    ReasonCode.PUBLICATION_CONFLICT: '成绩记录刚刚发生变化，请重新查看进度。',
    ReasonCode.TARGET_ALREADY_ACHIEVED: '这项目标已经达成，但没能确认是在练习开始之后完成的，换一项继续吧。',
    ReasonCode.TARGET_ALREADY_RECORDED: '这项目标已经在成长记录中记下，看看其他练习吧。',
    ReasonCode.CHART_UNAVAILABLE: '这首歌曲目前无法继续作为本周目标。',
    ReasonCode.COUNTER_UNKNOWN: '暂时无法确认这次游玩记录，更新成绩后再来看看。',
    ReasonCode.SCORE_UNAVAILABLE: '暂时还没能读到你的成绩。已经同步过的话请稍后重试，第一次更新可以先看「makina 帮助」。',
    ReasonCode.ACCOUNT_CHANGED: '账号或成绩刚刚发生变化，请重新查看进度。',
    ReasonCode.UNBOUND: '还没找到你的太鼓账号。请私聊机器人，用「绑定」加鼓众广场 ID 或 12 位 Hiroba 太鼓番完成绑定。',
    ReasonCode.SINGLE_ACCOUNT_REQUIRED: '请先选择一个已绑定的广场或 Hiroba 账号。按绑定顺序单独发「u1」「u2」等切换，再发「makina」。',
    ReasonCode.AUTHORIZATION_CHANGED: '暂时没能确认你的当前账号，请重新查看绑定后再试。',
    ReasonCode.RECOMMENDATION_UNAVAILABLE: '这项练习暂时无法继续，先看看其他练习吧。',
    ReasonCode.GOAL_PENDING: '这项练习还在进行中，更新成绩后再来看看吧。',
    ReasonCode.VERIFIED: '这项练习已经完成了。',
    ReasonCode.ACCEPTED: '这项练习已经开始记录，游玩后记得更新成绩。',
    ReasonCode.ABANDONED: '这项练习已放下，可以看看其他练习。',
    ReasonCode.PLAN_UPDATED: '已经为你更新了本周的选曲。',
    ReasonCode.TEMPORARILY_UNAVAILABLE: '暂时没能查看这条成长记录，请稍后再试。',
}
NATIVE_ERRORS = {'unbound': ReasonCode.UNBOUND, 'merged': ReasonCode.SINGLE_ACCOUNT_REQUIRED,
                 'unavailable': ReasonCode.SCORE_UNAVAILABLE, 'changed': ReasonCode.ACCOUNT_CHANGED}
COLLECTION_FEEDBACK = {
    'missing': '没找到这件商品，回商店看看吧。',
    'purchased': '兑换成功！称号已收入你的永久收藏。',
    'equipped': '称号已经戴好啦，回主页看看吧。',
    'unequipped': '已卸下称号，收藏仍在背包里。',
    'unowned': '还没有收藏这个称号，可以先去看看获得条件。',
}
EVENTS = {
    'PracticeVerified': '记下了一次练习。',
    'LegacyAchievement': '根据之前的成长记录解锁了永久成就。',
    'AchievementUnlocked': '解锁了新的永久成就。',
    'PlayerExchange': '一起换了一项本周练习。',
    'PreferencesUpdated': '更新了练习偏好。',
    'CycleIssued': '本周的练习计划已准备好，从现在开始一起积累成长。',
    'MissionAccepted': '固定了一项练习。',
    'MissionAbandoned': '放下了一项练习。',
    'MissionCompleted': '完成了一项练习。',
    'CompensationMission': '补记了一项已完成的练习。',
    'MissionReplaced': '为你换上了一项新的练习。',
    'CycleBudgetAdjusted': '一项练习暂时无法继续，本周计划已调整。',
    'RecommendationPlanRefreshed': '本周的练习已随选曲更新，固定的练习仍为你保留。',
    'CycleClosed': '这一周的练习告一段落，成长记录已经保存。',
    'WeeklyTier': '获得了本周的阶段奖励，收下经验和星砂。',
    'CompensationTier': '补上了之前练习的阶段奖励，经验和星砂已收到。',
    'GoalReward': '目标达成，收下了对应档位的经验和星砂。',
    'WeeklyExtra': '拿到了一项本周加成。',
    'WeeklyBond': '本周的练习让我们的羁绊更近了一些。',
    'CompensationBond': '之前练习带来的羁绊成长也已记下。',
}
HELP = f'''真希奈 · 一起练习
先选一个已绑定的广场或 Hiroba 账号，同步成绩后发「makina」。
历史成绩记在履历里，作为练习的起点。已有起点时，首次打开也可能看到后来的新练习。
从 {STARTS} 起，选喜欢的谱面练也能成长。能核实新游玩，没刷新最佳也算。
练完点主页的「更新并结算」，或用「makina 更新并结算」。只结算已有成绩可用「makina 结算」。
「makina 挑首歌」找推荐目标　「makina 回忆相册」看回忆和回信　「makina 羁绊故事」看故事和礼物
「makina 自主练习」看看最近练过的歌，挑一首放进「makina 清单」。
每周前 12 张能确认周次的不同谱面共享基础奖励。同谱只占一次，满额后继续记录进步、成就和回忆。无法确认哪周练的，只保留能核实的变化。

想挑战额外目标时，到「挑首歌」里选「推荐歌曲」，送达后直接游玩，不用另外接受。
「makina 任务」看当前推荐　「makina 适用目标」挑下一首
加入清单只记选曲。达成标有奖励的原推荐目标，才有额外的目标奖励。同谱同周从普通达成升到金合格，只补差额。
「推荐歌曲 换一批」结算并更新选曲。偏好在换批时生效，原目标和进度保留。
「makina 偏好」练习方向　「makina 强度」练习强度

「makina 周计划」本周成长与加成　「makina 奖励」逐笔收获
「makina 共同经历」「makina 个人回忆」「makina 成长对照」
「makina 回信」「makina 月报」「makina 季度」「makina 周年」
「makina 聊聊」可以加上「热身」「休息」或「回忆」
「makina 羁绊」「makina 故事」「makina 成就」「makina 履历」
「makina 商店」「makina 衣橱」「makina 背包」「makina 回忆」
「makina 历史」成长记录　「makina 更多」常用入口

回忆卡、周信、季度和周年可按页面提示预览分享。在群里预览，群友也看得见。
10 分钟内在原预览上确认或取消。重新预览会让旧卡失效。'''
WEEK_PENDING = '先慢慢积累本周成长，新的练习准备好后会出现在这里。'
HOME_HINT = '点下方按钮，看看本周练习吧。'
CONTINUOUS_NOTE = '自选和推荐共用基础名额，同一张谱面每周只占一次。\n满额后，进步、成就和回忆照常记录。'
BONUS_NOTE = '达成推荐目标才有额外目标奖励。\n同谱同周按最高一项计算，普通达成后升金只补差额。周加成另计。'
GOLD_NOTE = '每张谱的金合格条件看「makina 适用目标」或「makina 任务」。'
WEEK_RULE = '每周一 0 点重新计算，没用完的次数不累积。\n迟到的成绩能核实游玩时间时，记入原来的那一周。'
RULES = '规则说明'
CONTINUOUS_HINT = '游玩并更新成绩后，进度会自动更新。'
EMPTY_LISTS = {'practices': ('还没有推荐目标', '自己选歌也能成长。练完更新成绩，再看「makina 自主练习」。想试试额外目标，可以发「推荐歌曲」。'),
               'archived_practices': ('还没有换下来的推荐目标', '想回看自己练过的歌，可以翻开「makina 共同经历」。')}
CURRENT_BUTTON = ('当前推荐', 'makina 任务')
PREFERENCE_PENDING = '下次「推荐歌曲 换一批」时使用这里的偏好，当前目标和进度保留。'
ACHIEVEMENTS_HINT = '点下方的主题按钮，查看每项成就的阶段。'
THEME_HINT = '点下方按钮，查看每项成就的各个阶段。'
SHOP_HINT = '选择商品查看详情，核对价格后再兑换。'
INVENTORY_HINT = '选择喜欢的称号就能换上。'
MEMORIES_HINT = '选择一段回忆，翻开看看吧。'
MEMORIES_EMPTY = '选喜欢的谱面练一练。更新成绩后再回来看看，第一次练习就能翻开这一页。'
PREFERENCES_NOTE = '下次换一批生效 · 当前目标和进度保留'
PREFERENCES_HINT = '点下方按钮，换一种练习的节奏。'
PREFERENCE_SAVED = '记下啦。下次「推荐歌曲 换一批」生效，当前目标和进度保留。'
FOCUS_PROMPT = '想往哪个方向练习？选一个你感兴趣的方向吧。'
INTENSITY_PROMPT = '想轻松一些，还是试着往前走一步？'
FOCUS_NOTES = {'均衡': '每种练习都安排一些', '探索': '多安排一些没玩过的新谱', '成绩': '多安排一些成绩提升的目标',
               '专项': '多安排一些技术专项练习', '皇冠': '多安排一些皇冠挑战'}
INTENSITY_NOTES = {'轻松': '轻松目标多一些', '均衡': '三档目标搭配着来', '挑战': '挑战目标多一些'}
BOND_LINE = '一起练习的日子，会慢慢积累成我们的羁绊。'
REWARDS_EMPTY = '这一周还没有新的收获，慢慢练习就好。'
HISTORY_TITLE = '成长记录 · 按入账日'
HISTORY_EMPTY = '从接下来的练习开始，一起留下成长记录吧。'
BINDING_SCOPE = '这里只显示当前绑定能核实的练习。同一游戏账号的成长和奖励会保留。'
INHERITED = '根据之前的成长记录解锁。'
EMPTY_PRACTICES = '暂时还没有适合的练习，稍后再来看我吧。'
MISSING_CHART = '歌曲信息暂时无法显示'
GENERIC_ERROR = '暂时没能打开你的成长记录，请稍后再来找我。'


def week_rules(bonus):
    return (CONTINUOUS_NOTE, WEEK_RULE, *((BONUS_NOTE, GOLD_NOTE) if bonus else ()))


def stage_name(number):
    return STAGES[number - 1] if type(number) is int and 1 <= number <= len(STAGES) else '阶段奖励'


def feedback(code):
    return FEEDBACK.get(code, GENERIC_ERROR)


def pages_label(index, total, size=6):
    pages = max(1, (total + size - 1) // size)
    return f'第 {index}/{pages} 页' if index <= pages else f'这一页还没有记录，共 {pages} 页。'


def chart_line(chart):
    if not chart.name:
        return MISSING_CHART
    parts = [chart.name]
    if chart.difficulty:
        parts.append(chart.difficulty)
    if chart.stars:
        parts.append(f'{chart.stars}★')
    return ' · '.join(parts)


def settle_cheer(screen):
    """Makina's encouragement after a progress check that confirmed something new."""
    if not screen.notice.completed:
        return ''
    completed = [row for row in screen.practices if row.status == STATUS['completed']]
    if len({row.category for row in completed}) > 1:
        return '这周已经试过好几种练习了，一起把这些收获记下来吧。'
    if len(completed) >= 2:
        return '又一起完成了一项练习，慢慢累积也很棒。'
    return '这周的第一项练习完成啦。'


def gains(reward):
    return tuple((label, value) for label, value in (('成长值', getattr(reward, 'growth', 0)), ('经验', reward.experience),
                                                     ('星砂', reward.sand), ('羁绊', reward.bond)) if value)


def gain_line(row):
    if row.experience and row.experience == row.sand:
        return ' · '.join(filter(None, (f'经验和星砂各 +{row.sand}', row.bond and f'羁绊 +{row.bond}')))
    return ' · '.join(f'{label} +{value}' for label, value in gains(row))


def intensity(value):
    return INTENSITIES.get(value, value)


def bonus_amount(amount):
    return f'经验、星砂各 +{amount}'


def reward_line(growth):
    return f'最多 +{growth} 成长值'


def home_line(week):
    """Makina's one-line greeting on the home picture, chosen from the week's progress only."""
    if week.available_stages and week.stage >= week.available_stages:
        return '这周的阶段奖励都拿到了，真厉害。'
    if week.stage:
        return f'这周已经走到「{stage_name(week.stage)}」了，接下来也慢慢来就好。'
    if week.growth:
        return '这周已经开始积累成长了，慢慢来就好。'
    return '新的一周，先挑一项想试的练习吧。'


def notice_text(notice):
    if notice.code != NoticeCode.SETTLED:
        return '' if notice.code == NoticeCode.NONE else GENERIC_ERROR
    if notice.multiple_plays:
        return f'这次核实了 {notice.completed} 条游玩记录。'
    # A new record can arrive after all growth and rewards have been capped.
    return (f'这次新记下了 {notice.completed} 次游玩。' if notice.completed else
            '这次还没核实到新的游玩记录。')


STALE_BUTTON = '这个按钮已失效。请在当前聊天重新发送「makina」。'
STALE_EVALUATION = '练习进度已经更新，这条指令没有执行。请重新发送。'


def unsupported_button(command):
    return f'当前客户端暂不支持直接操作，可以发送「{command}」。'
