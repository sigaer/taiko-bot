"""The combined command uses the normal card renderer, including its text fallback."""
from taiko_bot.dan_grades import with_dan_promotion

from .models import Card, Panel, RenderedReply
from .safety import check_visible

HOME = ('返回主页', 'makina 主页')
HELP = ('查看帮助', 'makina 帮助')
ONLY = ('只结算已有成绩', 'makina 结算')
RETRY = ('重试更新', 'makina 更新并结算')
LINKS = (('本周成长', 'makina 周计划'), ('最近练过', 'makina 自主练习'),
         ('推荐目标', 'makina 适用目标'), ('练习清单', 'makina 清单'), ('奖励记录', 'makina 奖励'), HOME)
PROBLEMS = {
    'unbound': ('请先绑定自己的游戏账号。', (HELP,)),
    'merged': ('合并视图只可查询。请先切换到一个真实账号。', (HELP, HOME)),
    'manual': ('手动账号不能在线更新。可以切换到国服或 Hiroba 账号。', (ONLY, HOME)),
    'changed': ('绑定已变化或权限已失效。请确认当前账号后再试。', (HELP, HOME)),
    'unavailable': ('暂时无法核对当前账号，本次未结算。', (RETRY, HOME)),
    'disabled': ('国服同步暂未开放，本次未结算。', (ONLY, HOME)),
    'credential': ('Hiroba 登录授权不可用。请在私聊重新绑定，本次未结算。', (ONLY, HELP, HOME)),
    'cooldown': ('正在更新或处于冷却期，本次未结算。', (ONLY, RETRY, HOME)),
    'incomplete': ('只取得部分成绩，本次未结算。', (ONLY, RETRY, HOME)),
    'upstream': ('成绩同步未完成，本次未结算。', (ONLY, RETRY, HOME)),
    'expired': ('成绩已经变化，上次结果已过期。可以查看本周成长。', (('本周成长', 'makina 周计划'), RETRY, HOME)),
    'unknown': ('上次更新结果未能确认，不会重复同步。可单独结算已有成绩。', (ONLY, HOME)),
    'busy': ('更新服务暂不可用，本次未结算。', (ONLY, RETRY, HOME)),
    'settle': ('成绩已更新，结算未完成。', (('重试结算', 'makina 结算'), HOME)),
}


def _reply(card, links, qq):
    text = card.transcript()
    check_visible(text, links)
    reply = RenderedReply(text, links, card)
    if qq:
        from ..quick_actions import with_keyboard
        return with_keyboard(reply, links)
    from .inline import complete
    return complete(reply)


def failed(reason, qq, source=''):
    message, links = PROBLEMS.get(reason, PROBLEMS['upstream'])
    tip = '稍后再试，或先查看已经保存的成绩。' if reason == 'cooldown' else ''
    if tip and source in ('wahlap', 'hiroba'):
        tip = ('国服每 3 分钟' if source == 'wahlap' else 'Hiroba 每小时') + '可更新一次。'
    if reason == 'settle':
        tip = '重试时只结算已保存的成绩。'
    return _reply(Card('更新并结算', '', (Panel('当前状态', message, tip),)), links, qq)


def settled(facts, qq, *, recovered=False):
    source = '国服' if facts['source'] == 'wahlap' else 'Hiroba '
    if facts['baseline']:
        change = '首次同步，已建立成绩基准'
    elif facts['changed']:
        change = f"{facts['changed']} 张谱面有变化，{facts['improved']} 张刷新最佳"
    else:
        change = '未发现可确认的谱面成绩变化'
    note = '本次使用公开成绩。' if facts['public'] else ''
    note = with_dan_promotion(note, {'danPromotion': facts['promotion']}).strip()
    plays = f"新确认 {facts['plays']} 条练习记录" if facts['plays'] else '暂无新确认的练习'
    detail = []
    if facts['first']:
        detail.append('首次建立成长档案，已有成绩不会当作新练习。')
    if facts['multiple']:
        detail.append('一条记录可能包含多次游玩。')
    if facts['pending']:
        detail.append('部分练习仍待核实，证据补全后再确认。')
    own = facts['independent']
    breakdown = f"推荐谱面 +{facts['growth'] - own}　·　自主练习 +{own}"
    if facts['late']:
        breakdown += '\n包含往周补记。'
    panels = (Panel(source + '成绩', change, note, '已更新', True),
              Panel('练习记录', plays, '\n'.join(detail)),
              Panel('成长贡献', f"成长 +{facts['growth']}", breakdown),
              Panel('本次入账', f"经验 +{facts['exp']}　·　星砂 +{facts['sand']}　·　羁绊 +{facts['bond']}"))
    subtitle = '上次结算结果 · 未重复更新或发奖' if recovered else '成绩已更新，结算完成'
    return _reply(Card('更新并结算', subtitle, panels), LINKS, qq)
