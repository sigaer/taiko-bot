"""Review routes. A button step must be present on the preceding *actual* reply."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    title: str
    command: str = 'makina'
    button: str = ''
    via: str = ''
    first_of: str = ''
    day: int | None = None
    songs: tuple[int, ...] = ()
    score: int = 0
    combo: bool = False
    perfect: bool = False

    def apply(self, room):
        changes = []
        if self.day is not None:
            room.day(self.day)
            changes.append(f'时间推进到 {room.stamp[:10]}')
        if self.songs:
            room.play(self.songs, self.score, combo=self.combo, perfect=self.perfect)
            what = f'《{room.catalog[self.songs[0] - 1]["song_name"]}》' if len(self.songs) == 1 else f'{len(self.songs)} 张谱'
            how = '全良' if self.perfect else '全连' if self.combo else ''
            score = f'{self.score:,} 分' if self.score else ''
            changes.append(' · '.join(filter(None, (f'合成游玩并同步 {what}', score, how))))
        return '，'.join(changes)

    def resolve(self, reply):
        if self.via and self.via not in {action for label, action in reply.controls}:
            raise ValueError(f'缺少菜单 {self.via}')
        if self.first_of:
            return next(action for _, action in reply.controls if action.startswith(self.first_of))
        if not self.button:
            return self.command
        links = [action for label, action in reply.controls if label == self.button]
        if len(links) != 1:
            raise ValueError(f'需要按钮「{self.button}」，实际收到 {reply.controls}')
        return links[0]


@dataclass(frozen=True)
class Actor:
    slug: str
    name: str
    alias: str
    note: str
    route: tuple[Step, ...]
    known: int = 18


def show(title, page='', **changes):
    return Step(title, ('makina ' + page).strip(), **changes)


def tap(title, label):
    return Step(title, button=label)


ACTORS = (
    Actor('mixed', '综合练习', '风灯', '从周信挑两首歌，一首来自推荐，一首由自己选。', (
        show('读这一周的信', '回信'),
        tap('加入推荐目标', '加入第 1 首'),
        show('回到同一封信', '回信'),
        tap('加入自主练习', '加入第 2 首'),
        show('再看清单', '清单'),
        show('回看周信', '回信'),
        tap('翻到上一封', '上一封'),
        show('返回本周', '回信'),
        tap('分享前预览', '分享这一周'),
        tap('取消分享', '取消分享'),
        show('重新打开周信', '回信'),
        tap('再次预览', '分享这一周'),
        tap('确认生成分享图', '确认分享'),
        show('练自己选的歌', '结算', songs=(13,), score=836_000),
        show('核对推荐目标', '适用目标'),
        show('达到普通目标', '结算', songs=(10,), score=900_000),
        show('再打一局', '结算', songs=(10,)),
        show('从普通升到金合格', '结算', songs=(10,), score=940_000),
        show('重复结算', '结算'),
        show('查看本周奖励', '奖励'),
        show('回看清单成绩', '清单'),
        show('整理练习清单', '延续清单'),
        show('达成和升金记在哪', '个人回忆'),
        Step('核对后来的金合格', first_of='makina 回忆卡 '),
    )),
    Actor('solo', '只练自选曲', '青禾', '不使用推荐。从历史起点到第一次周信、月报和周年。', (
        show('建立成绩起点'),
        show('第一次自己选曲', songs=(13,)),
        show('找刚练过的歌', '自主练习', via='makina 挑首歌'),
        tap('放进练习清单', '加入第 1 首'),
        show('同谱进步', '结算', songs=(13,), score=849_500),
        show('再次查看', '结算'),
        show('对照清单', '清单'),
        show('积累本周羁绊', '羁绊'),
        show('第一张回忆卡', '回忆卡 1'),
        tap('放进收藏', '收藏'),
        tap('移出收藏', '移出收藏'),
        show('跨周回访', '回信', day=8),
        show('同谱全连', '结算', songs=(13,), score=921_000, combo=True),
        show('共同经历', '共同经历'),
        show('每月回顾', '月报', day=32),
        show('第一章纪念卡', '季度 1', day=89),
        show('周年信', '周年', day=366),
    )),
    Actor('new', '全新账号', '晴子', '从没有游玩记录的绑定账号开始，第一次打鼓后更新。', (
        show('第一次见面'),
        show('看看起点', '自主练习', via='makina 挑首歌'),
        show('第一次通关', songs=(19,), score=680_000),
        show('第一份成长', '成长'),
        show('第一项成就', '成就'),
        show('第一篇故事', '故事 1'),
        show('随便聊聊', '聊聊'),
        show('想了解更多', '帮助'),
    ), known=0),
    Actor('legacy', '老玩家', '松果', '带着 140 张历史成绩、全连和全良皇冠第一次打开。', (
        show('保留历史起点'),
        show('看看原有成绩', '履历'),
        show('核对本周成长', '周计划'),
        show('自选新成绩', '结算', songs=(9,), score=892_000),
        show('这首第一次全良', '结算', songs=(9,), perfect=True),
        show('对照两次进步', '成长对照'),
        show('个人回忆', '个人回忆'),
        show('固定纪念册', '回忆'),
        show('更多玩法', '更多'),
    ), known=140),
    Actor('slow', '低频玩家', '芥末', '周末只敲一首。隔周练同一张，看看旧记录和空周。', (
        show('几张旧成绩'),
        show('周六练一首', '结算', day=5, songs=(1,)),
        show('上周的信', '回信', day=8),
        show('已入账的羁绊', '羁绊'),
        show('翻过空白的一周', '回信', day=19),
        show('又一个周末', '结算', songs=(1,), score=844_000),
        show('本周练习', '周计划'),
        show('积攒收藏目标', '收藏目标 304'),
    ), known=4),
    Actor('shop', '高频玩家', '采音', '每周练满 12 张，还有一张新成绩。用赚到的星砂试穿和兑换。', (
        show('四周后的主页'),
        show('用满十二张名额', '结算', songs=tuple(range(1, 13))),
        show('第十三张全连', '结算', songs=(13,), score=924_500, combo=True),
        show('核对基础成长', '周计划'),
        show('找到这次全连', '个人回忆'),
        Step('翻开回忆卡', first_of='makina 回忆卡 '),
        tap('收藏回忆', '收藏'),
        show('读上周的回信', '回信'),
        tap('放进出勤清单', '加入第 1 首'),
        show('核对练习清单', '清单'),
        show('查看成长礼物', '成长礼物'),
        show('逛装扮商店', '商店 装扮'),
        tap('看本季主题', '本季主题'),
        tap('试穿围巾', '暖雪围巾'),
        tap('设为收藏目标', '设为收藏目标'),
        tap('取消收藏目标', '取消目标'),
        show('试试初雪蓝', '试穿 301'),
        tap('核对价格', '核对价格'),
        tap('确认兑换', '确认兑换'),
        tap('装备新配色', '换上'),
        show('看换装后的主页'),
        show('查看衣橱', '衣橱'),
        tap('找已装备的配色', '配色'),
        tap('卸下配色', '卸下配色'),
        show('试穿多件搭配', '试穿 303 301'),
        show('回看第一季', '季度 1', day=90),
        show('一年后的信', '周年', day=366),
        tap('预览匿名周年卡', '分享周年卡'),
        tap('取消分享', '取消分享'),
    )),
    Actor('stuck', '长期卡关', '枫', '先看同一张谱六周没有刷新的经历，再看之后的目标达成和第一次全连。', (
        show('换一首也可以'),
        show('看看其他目标', '适用目标'),
        show('继续原来的谱', '结算', songs=(10,)),
        show('同谱再次游玩', '结算', songs=(10,)),
        show('没有刷新最佳', '共同经历'),
        show('本周仍有成长', '羁绊'),
        show('最近的回忆', '个人回忆'),
        show('聊聊休息', '聊聊 休息'),
        show('下一封周信', '回信', day=43),
        show('终于过线', '结算', songs=(10,), score=901_200),
        show('再看这段经历', '共同经历'),
        show('刷新最佳并全连', '结算', songs=(10,), score=951_000, combo=True),
        show('两次突破分开看', '共同经历'),
    )),
    Actor('return', '回归玩家', '叶月', '隔了一个半月才打开，看看旧目标和这次的新变化。', (
        show('再次打开'),
        show('曾经的练习', '聊聊 回忆'),
        show('重新热身', '聊聊 热身'),
        show('回看旧目标', '适用目标'),
        show('回来后的第一首', '结算', songs=(10,), score=900_500),
        show('看这一页回忆', '个人回忆'),
        show('重读自己的记录', '共同经历'),
        show('下一次想练什么', '清单'),
    )),
    Actor('max', '满级玩家', '苍空', '只练自选曲到成长满级，继续读故事、搭配常驻的往季装扮。', (
        show('满级主页'),
        show('成长档案', '成长'),
        show('最后的羁绊阶段', '羁绊'),
        show('给搭档一个称呼', '称呼 小夏'),
        show('读最后一篇故事', '故事 16'),
        show('查看所有礼物', '成长礼物'),
        show('逛档案商店', '档案商店'),
        show('翻回第一季', '主题 1'),
        tap('试穿旧季服装', '暖雪围巾'),
        tap('核对常驻价格', '核对价格'),
        tap('兑换服装', '确认兑换'),
        tap('换上服装', '换上'),
        show('看看现在的搭配'),
        show('满级后的练习', '结算', songs=(13,), score=993_000, combo=True),
    )),
    Actor('year', '周年玩家', '云帆', '一年里每四周练三张谱，回顾章节、随笔和周年信。', (
        show('一年后再见'),
        show('一周年的信', '周年'),
        tap('预览周年卡', '分享周年卡'),
        tap('取消分享', '取消分享'),
        show('看看成长对照', '成长对照'),
        show('现在的章节', '季度'),
        show('第一章纪念卡', '季度 1'),
        show('章节随笔', '季度 1 随笔'),
        show('预览季度卡', '分享 季度 1'),
        tap('确认生成分享图', '确认分享'),
        show('个人回忆', '个人回忆'),
        show('看第一张卡', '回忆卡 1'),
        tap('分享预览', '分享预览'),
        tap('生成匿名卡', '确认分享'),
    )),
)
