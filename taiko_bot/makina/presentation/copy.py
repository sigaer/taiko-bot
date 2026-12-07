"""The single vocabulary for Makina text, feedback and button labels."""
from ..reason_codes import NoticeCode, ReasonCode

LEVELS = {'daily': '日常陪伴', 'growth': '成长训练', 'stretch': '特别挑战'}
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
         '装备': 'wear_result', '卸下称号': 'wear_result', '选择练习': 'practice_buttons', '偏好': 'preferences', '方向': 'focus', '强度': 'intensity', '替换': 'replace', '主页': 'home', '成长': 'growth', '羁绊': 'bond', '周计划': 'week', '状态': 'week',
         '同谱目标': 'chart_goals', '长期关注': 'pinned', '历史练习': 'archived_practices', '本周练习记录': 'week_records',
         '任务': 'practices', '委托': 'commissions', '详情': 'detail', '接受': 'accept', '放弃': 'abandon',
         '结算': 'settle', '奖励': 'rewards', '历史': 'history'}
FEEDBACK = {
    ReasonCode.NONE: '',
    ReasonCode.SOURCE_INTERVAL_INVALID: '暂时无法确认这次游玩，请稍后更新成绩再试。',
    ReasonCode.PUBLICATION_CONFLICT: '成绩记录刚刚发生变化，请重新查看进度。',
    ReasonCode.TARGET_ALREADY_ACHIEVED: '这项目标已经达成，但没能确认是在练习开始之后完成的，换一项继续吧。',
    ReasonCode.TARGET_ALREADY_RECORDED: '这项目标已经在成长记录中记下，看看其他练习吧。',
    ReasonCode.CHART_UNAVAILABLE: '这首歌曲目前无法继续作为本周目标。',
    ReasonCode.COUNTER_UNKNOWN: '暂时无法确认这次游玩记录，更新成绩后再来看看。',
    ReasonCode.SCORE_UNAVAILABLE: '暂时还没能读到你的成绩，更新成绩后再来找我吧。',
    ReasonCode.ACCOUNT_CHANGED: '账号或成绩刚刚发生变化，请重新查看进度。',
    ReasonCode.UNBOUND: '还没找到你的太鼓账号。先完成绑定，再来和我一起练习吧。',
    ReasonCode.SINGLE_ACCOUNT_REQUIRED: '请先选择一个已绑定的太鼓账号，再来查看练习。',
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
    'WeeklyBond': '本周的练习让我们的羁绊更近了一些。',
    'CompensationBond': '之前练习带来的羁绊成长也已记下。',
}
HELP = '''真希奈 · 一起练习
发送「推荐歌曲」拿到一批目标，直接去游玩，不用另外接受。
更新成绩后再发「推荐歌曲」，能看到每个目标是否已达成、完成了多少。
发送「推荐歌曲 换一批」时结算这一批，并换上新的目标。
发送「makina」打开主页，点图片下方的按钮查看练习、成长、成就、商店和回忆。
也可以直接发送：
「makina 任务」当前练习　「makina 周计划」本周成长与奖励次数
「makina 详情 编号」查看某一项练习，编号写在练习列表里
「makina 奖励」本周收获　「makina 历史」成长记录
「makina 成就」「makina 商店」「makina 背包」「makina 回忆」
「makina 履历」太鼓成绩收藏与里程碑
每张谱面每周奖励一次，每周一 0 点重新计算；目标不会过期。'''
STEPS = ('开始记录', '去游玩', '更新成绩', '自动核验')
RECOMMENDED = '来自本周为你挑选的歌曲'
WEEK_PENDING = '先慢慢积累本周成长，新的练习准备好后会出现在这里。'
HOME_HINT = '点下方按钮，看看本周练习吧。'
CONTINUOUS_NOTE = '每张谱面每周奖励一次。次数用完后，成绩、皇冠和成就仍会照常记录。'
WEEK_RULE = '每周一 0 点重新计算，没用完的次数不累积；隔周才更新的成绩，算在实际游玩的那一周。'
CONTINUOUS_HINT = '游玩并更新成绩后，进度会自动更新。'
CONTINUOUS_REPLACE = '持续练习不用单独替换。发送「推荐歌曲 换一批」就能换上新目标，这项练习仍会保留。'
EMPTY_LISTS = {'practices': ('还没有持续练习', '发送「推荐歌曲」拿到一批目标后，会自动出现在这里。'),
               'pinned': ('还没有长期关注的练习', '在练习详情里点「固定到长期关注」，换一批后也会一直保留。'),
               'archived_practices': ('还没有历史练习', '换下来的练习会收在这里。')}
PREFERENCE_PENDING = '偏好会先记下来；现在「推荐歌曲」的选曲还不会随它变化。'
PRACTICES_HINT = '点图片下方的编号按钮，查看每项练习的目标。'
DETAIL_LINES = {STATUS['offered']: '已经开始记录啦，直接去游玩吧。更新成绩后，打开真希奈主页或点「刷新进度」就能看到。',
                STATUS['accepted']: '这项练习已固定，换一批推荐也会保留。游玩并更新成绩后，打开真希奈主页或点「刷新进度」就能看到。',
                STATUS['completed']: '这项练习已经完成啦，辛苦了。'}
START_PENDING = '这项练习的成绩起点还没能确认，更新成绩后再来看看。'
ACHIEVEMENTS_HINT = '点下方的主题按钮，查看每项成就的阶段。'
THEME_HINT = '点下方按钮，查看每项成就的各个阶段。'
SHOP_HINT = '点下方按钮查看称号详情，确认后再兑换。'
INVENTORY_HINT = '点下方按钮换上喜欢的称号。'
MEMORIES_HINT = '点下方按钮，翻开每一段回忆。'
MEMORIES_EMPTY = '游玩本周练习并更新成绩后，查看推荐歌曲或真希奈页面，就能一起留下成长回忆。'
PREFERENCES_NOTE = '只影响尚未固定的练习'
PREFERENCES_HINT = '点下方按钮，换一种练习的节奏。'
PREFERENCE_SAVED = '记下啦。已有目标会继续保留。'
FOCUS_PROMPT = '想往哪个方向练习？选一个你感兴趣的方向吧。'
INTENSITY_PROMPT = '想轻松一些，还是试着往前走一步？'
FOCUS_NOTES = {'均衡': '每种练习都安排一些', '探索': '多安排一些没玩过的新谱', '成绩': '多安排一些成绩提升的目标',
               '专项': '多安排一些技术专项练习', '皇冠': '多安排一些皇冠挑战'}
INTENSITY_NOTES = {'轻松': '以日常陪伴为主', '均衡': '陪伴和训练搭配着来', '挑战': '训练和挑战多一些'}
BOND_LINE = '一起练习的日子，会慢慢积累成我们的羁绊。'
REWARDS_EMPTY = '这一周还没有新的收获，慢慢练习就好。'
HISTORY_EMPTY = '从接下来的练习开始，一起留下成长记录吧。'
INHERITED = '根据之前的成长记录解锁。'
EMPTY_PRACTICES = '暂时还没有适合的练习，稍后再来看我吧。'
MISSING_CHART = '歌曲信息暂时无法显示'
MISSING_PRACTICE = '没找到这项本周练习，回到本周计划再看看吧。'
GENERIC_ERROR = '暂时没能打开你的成长记录，请稍后再来找我。'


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
    return tuple((label, value) for label, value in (('成长值', reward.growth), ('经验', reward.experience),
                                                     ('星砂', reward.sand), ('羁绊', reward.bond)) if value)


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


def detail_line(row):
    """Makina's line under a practice card: the row's own feedback first, else a status hint."""
    message = feedback(row.feedback) if row.feedback != ReasonCode.ACCEPTED else ''
    if message:
        return message
    if not row.started and row.status in (STATUS['offered'], STATUS['accepted']):
        return START_PENDING
    return DETAIL_LINES.get(row.status, '这项练习先放在这里，看看其他练习吧。')


def notice_text(notice):
    messages = {
        NoticeCode.NONE: '',
        NoticeCode.EXCHANGED: '换好了！去本周练习看看新的选曲吧。',
        NoticeCode.EXCHANGE_EMPTY: '目前没有合适的同类练习可换，本次没有使用次数。',
        NoticeCode.EXCHANGE_LIMIT: '这周的两次替换机会都用过啦，下周可以再换。',
        NoticeCode.EXCHANGE_ACCEPTED: '这项练习已经固定了。想换的话，请先点「放弃练习」。',
        NoticeCode.INITIALIZED: '本周的练习准备好了，从今天开始一起积累成长。',
        NoticeCode.PRACTICE_NOT_FOUND: MISSING_PRACTICE,
        NoticeCode.ALREADY_HANDLED: '这项练习的状态已经更新，回到计划再看看吧。',
        NoticeCode.ALREADY_ABANDONED: '这项练习已经放下了，看看其他练习吧。',
        NoticeCode.ACCEPTED: '约好了，这项练习会为你保留，换一批推荐也不会被换掉。完成后记得更新成绩。',
        NoticeCode.ABANDONED: '这项练习先放下了，其他固定的练习会继续为你保留。',
        NoticeCode.CANNOT_ACCEPT: feedback(notice.reason),
        NoticeCode.SETTLED: (f'这次新记下了 {notice.completed} 次游玩，成长已经更新。' if notice.completed else
                             '这次没有新的游玩记录。游玩并更新成绩后，再来看看吧。'),
    }
    return messages.get(notice.code, GENERIC_ERROR)


def unsupported_button(command):
    return f'当前客户端暂不支持直接操作，可以发送「{command}」。'
