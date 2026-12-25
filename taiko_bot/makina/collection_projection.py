"""Select public names, user-facing numbers and dates from trusted catalogs only."""
from datetime import datetime
from itertools import groupby
from zoneinfo import ZoneInfo

from .collection_catalog import ACHIEVEMENTS, BY_ID, TITLES
from .wardrobe_catalog import TITLES as THEME_TITLES
from .memory_projection import ENTRIES, project_memories
from .presentation import copy
from .presentation.models import CollectionDisplay, FamilyDisplay, StageDisplay, TitleDisplay


def project_collection(data, catalog):
    unlocked = data.get('unlocked', {})
    counts = data.get('achievement_counts', {})
    families = []
    for number, (key, grouped) in enumerate(groupby(ACHIEVEMENTS, key=lambda s: s.family), 1):
        stages = tuple(grouped)
        first = stages[0]
        rows = tuple(StageDisplay(s.name, s.threshold, s.id in unlocked, bool(unlocked.get(s.id)),
                                  BY_ID[s.item_id].name if s.item_id else '') for s in stages)
        families.append(FamilyDisplay(number, first.family_name, first.theme, first.rule, first.unit,
                                      counts.get(key, 0), rows))
    inventory = data.get('inventory', {})
    titles = tuple(TitleDisplay(t.number, t.name, t.description, t.price,
                   datetime.fromtimestamp(inventory[t.id], ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d')
                   if t.id in inventory else '', t.id == data.get('equipped'),
                   '履历里程碑' if t.id.startswith('legacy_') else '星砂兑换' if t.price else '成长成就') for t in TITLES)
    # Theme titles are sold on their own pages. Once collected they sit with the other titles.
    titles += tuple(TitleDisplay(t.number, t.name, t.description, None,
                    datetime.fromtimestamp(inventory[t.id], ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d'),
                    t.id == data.get('equipped'), '主题收藏') for t in THEME_TITLES if t.id in inventory)
    notices = []
    for key, lead in [('inherited', '根据此前已验证的成长记录解锁'), ('added', '新成就')]:
        newly_unlocked = set(data.get(key, ()))
        stages = [s for s in ACHIEVEMENTS if s.id in newly_unlocked]
        if stages:
            text = '、'.join(s.name for s in stages[:3])
            notices.append(f'{lead} · {text}' + (f' 等 {len(stages)} 项' if len(stages) > 3 else ''))
            earned = list(dict.fromkeys(BY_ID[s.item_id].name for s in stages if s.item_id))
            if earned:
                notices.append('获得称号 · ' + '、'.join(earned))
    new = [ENTRIES[k][1] for k in data.get('new_memories', ()) if k in ENTRIES]
    if new:
        notices.append('回忆解锁 · ' + '、'.join(new[:2]) + (f' 等 {len(new)} 段' if len(new) > 2 else ''))
    if data.get('new_personal'):
        notices.append(f"个人回忆 · 新收下 {data['new_personal']} 张「makina 个人回忆」")
    return CollectionDisplay(tuple(families), titles, copy.COLLECTION_FEEDBACK.get(data.get('collection_outcome'), ''),
                             '\n'.join(notices), data.get('collection_outcome') == 'review',
                             project_memories(data.get('memories', ()), catalog))
