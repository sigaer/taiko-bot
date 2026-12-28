"""Join separate synthetic button, image and legacy text runs. Never infer a click from a request."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path

from taiko_bot.makina.card_choices import requires_reply
from taiko_bot.makina.public_preview import PUBLIC


def table(path):
    with path.open(encoding='utf-8-sig') as file:
        return list(csv.reader(file, delimiter='\t'))[1:]


def write(output, name, heading, rows):
    with (output / f'release-0546-{name}.tsv').open('w', encoding='utf-8-sig', newline='') as file:
        writer = csv.writer(file, delimiter='\t', lineterminator='\n')
        writer.writerow(heading.split())
        writer.writerows(rows)


def compare_commands(root, output):
    group, private, one = (table(root / f'{name}.tsv') for name in ('group', 'c2c', 'onebot'))
    assert group == private and len(group) == len(one) == 405
    assert all(row[:2] == other[:2] for row, other in zip(group, one))
    rows = [(*g[:3], o[2], g[3]) for g, o in zip(group, one)]
    write(output, 'commands', '原指令 页面 QQ群聊及私聊首行 OneBot文字首行 两端一致的QQ键盘', rows)


def index(scan):
    data = {(page, n): (label, cmd, result) for page, n, label, cmd, result in scan['sweep']}
    assert len(data) == len(scan['sweep']) == sum(
        len(v['keys']) for v in (*scan['pages'].values(), *scan['menus'].values()))
    return data


def audit(baseline, root, output):
    archive = table(Path('reports/makina/release-0542-actions.tsv'))
    origins = {(r[0], r[1], r[2], r[4]): r[3] for r in archive}
    stats, pages, boards, actions = Counter(), [], [], []
    for scene in json.loads(baseline.read_text()):
        slug = scene['id']
        group, private, plain = (json.loads((root / channel / f'{slug}.json').read_text())
                                 for channel in ('group', 'c2c', 'onebot'))
        assert set(scene['pages']) == group['pages'].keys() == private['pages'].keys() == plain['pages'].keys()
        g_index, p_index = index(group), index(private)
        assert g_index == p_index, slug
        assert group['menus'].keys() == private['menus'].keys()
        for key, now in {**group['pages'], **group['menus']}.items():
            menu = key in group['menus']
            other = private['menus' if menu else 'pages'][key]
            for field in ('headline', 'keys', 'image', 'links', 'pressed', 'size', 'external'):
                assert now.get(field) == other.get(field), (slug, key, field)
            assert not now.get('missing'), (slug, key, now.get('missing'))
            old = scene['pages'].get(key, {})
            if not menu:
                assert not plain['pages'][key]['keys']
            if now['image']:
                assert now['size'] and other['size']
            original, keys = old.get('keyboard', []), now['keys']
            stats['原位置'] += len(original)
            stats['新增菜单' if menu else '原页'] += 1
            stats['图片'] += now['image']
            stats['菜单键' if menu else '原页现键'] += len(keys)
            stats['引用'] += sum(requires_reply(cmd) for label, cmd in keys)
            pages.append((slug, key, old.get('title', key), len(original), len(keys),
                          '×'.join(map(str, now.get('size', []))) or '文字', now['headline']))
            for i in range(max(len(original), len(keys))):
                prev = original[i] if i < len(original) else ['', '']
                label, cmd, result = g_index[key, i + 1] if i < len(keys) else ('', '', '')
                if i < len(keys):
                    assert [label, cmd] == keys[i]
                    stats['独立上游' if result == '独立上游入口' else '重入'] += 1
                if prev[1].startswith(('makina 试穿', 'makina 试戴')):
                    stats['原试穿'] += 1
                    assert cmd.startswith(('makina 试穿 ', 'makina 试戴 ')) and prev[0] == label
                if cmd.startswith(('makina 试穿 ', 'makina 试戴 ')):
                    assert not requires_reply(cmd) and cmd.split(' ', 2)[-1] in PUBLIC
                    stats['公开预览'] += 1
                boards.append((slug, key, i+1, *prev, label, cmd, '原卡' if requires_reply(cmd) else '直达' if cmd else '', result))
            if menu:
                continue
            assert len(now['links']) == len(old['buttons'])
            for edge, link in zip(old['buttons'], now['links']):
                dest, action = edge['to'], edge['command']
                origin = origins.pop((slug, key, dest, action))
                path = link['path']
                assert path and path[0] in {wire for _, wire in keys}
                child = group['pages'][dest]
                assert child['pressed'] == path[-1]
                assert plain['pages'][dest]['pressed'] == action
                assert '没有执行' not in child['headline']
                stats['内部'] += 1
                stats[f'{len(path)}步'] += 1
                if origin == '手输':
                    stats['原手输'] += 1
                    stats[f'原手输{len(path)}步'] += 1
                if '加入清单 ' in action:
                    delta = child['totals']['checklist'] - now['totals']['checklist']
                    if delta:
                        assert delta > 0
                        stats['清单增加'] += 1
                    elif '暂时没有适合' in child['headline']:
                        stats['无候选'] += 1
                    else:
                        assert '已在清单' in link['label']
                        stats['已加入'] += 1
                stats['分享'] += '分享' in action
                actions.append((slug, key, dest, origin, action, ' → '.join(edge['via'] + [edge['wire']]),
                                len(edge['via']) + 1, ' → '.join(path), len(path), child['headline']))
            assert len(now['external']) == len(old['external'])
            for (_, cmd, _), updated in zip(old['external'], now['external']):
                assert origins.pop((slug, key, '外部', cmd)) == '外部指令'
                assert updated in {t for _, t in keys}
                stats['外部'] += 1
                actions.append((slug, key, '外部', '外部指令', cmd, cmd, 1, updated, 1, '出口核对，独立验证上游'))
    assert not origins
    assert [stats[name] for name in ('原页', '原位置', '原试穿', '内部', '原手输', '外部', '分享')] == [
        1295, 8691, 198, 1208, 470, 179, 122]
    compare_commands(root, output)
    write(output, 'actions', '旅程 页 目标页 0.52.1 原业务动作（合成对象） 0.54.5路径 原点击数 QQ群聊与私聊路径 现点击数 合成回复摘要', actions)
    write(output, 'pages', '旅程 页 原页标题或新增菜单 原键数 现键数 两端图文 现回复摘要', pages)
    write(output, 'keyboard', '旅程 页 位置 原标签 原正文 现标签 现正文 定位 两端重入首行', boards)
    print(dict(stats))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('baseline', type=Path)
    parser.add_argument('records', type=Path)
    parser.add_argument('--out', type=Path, default=Path('reports/makina'))
    args = parser.parse_args()
    audit(args.baseline, args.records, args.out)
