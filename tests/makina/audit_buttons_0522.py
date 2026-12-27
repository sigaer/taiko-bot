"""Compare the fixed 0.52.1 branches and the adapter-captured --audit recordings."""
import argparse
import asyncio
from collections import Counter
import csv
import json
from pathlib import Path
import re


def load(path):
    raw = path.read_text()
    if path.suffix == '.html':
        raw = raw.split('id="data">')[1].split('</script>')[0]
    return {s['id']: s['pages'] for s in json.loads(raw)}


def compare(base, group, c2c, onebot, output):
    old, group, private, one = (load(p) for p in (base, group, c2c, onebot))
    stats, differences, rows = Counter(), Counter(), []
    assert list(old) == list(group) == list(private) == list(one)
    for slug, pages in old.items():
        boards = (group[slug], private[slug], one[slug])
        assert all(pages.keys() == s.keys() for s in boards)
        for key, before in pages.items():
            stats['回复'] += 1
            stats['原键盘'] += len(before['keyboard'])
            g, c, plain = (s[key] for s in boards)
            assert g['keyboard'] == c['keyboard'] and not plain['keyboard']
            assert g['command'] == c['command'] == plain['command'] == before['command']
            assert g['text'] == c['text']
            assert len(g['keyboard']) <= 10
            stats['新键盘'] += len(g['keyboard'])
            assert not re.search(r'~[a-z0-9]+|#[a-f0-9]{12}|[\u200b-\u200f\u2060-\u206f\ufeff]|'
                                 r'加入清单 (?:目标|自主) [0-9]+', g['text'] + str(g['keyboard']))
            for current in (g, c, plain):
                delta = {field for field, value in before['totals'].items() if current['totals'][field] != value}
                assert not delta - {'visits'}, (slug, key, delta)
                assert current['external'] == before['external']
                assert len(current['buttons']) == len(before['buttons'])
            if g['totals'].get('visits') != before['totals'].get('visits'):
                differences['分层或结算产生额外送达的回复'] += 1
            for index, b in enumerate(before['buttons']):
                stats['原手输' if b['manual'] else '原可点'] += 1
                paths = []
                for page, scene in ((g, group[slug]), (c, private[slug])):
                    after = page['buttons'][index]
                    assert all(b[k] == after[k] for k in ('command', 'to', 'label'))
                    assert not after['manual'] and after['wire']
                    path = [*after['via'], after['wire']]
                    assert path[0] in {k[1] for k in page['keyboard']}
                    dest = scene[after['to']]
                    assert dest['pressed'] == path[-1], (slug, key, dest['pressed'], path)
                    assert '已失效' not in dest['text'] and '没有执行' not in dest['text']
                    paths.append(' → '.join(path))
                assert paths[0] == paths[1]
                if b['manual']:
                    assert b['command'] in plain['onebot']
                result = dest['text'].replace('\n\n', '\n').splitlines()
                summary = ' · '.join(result[:2])[:90]
                if '加入清单 ' in b['command']:
                    stats['加入清单'] += 1
                    n = dest['totals']['checklist'] - g['totals']['checklist']
                    if n:
                        stats['加歌成功'] += 1
                    elif '暂时没有适合' in dest['text']:
                        stats['无候选'] += 1
                    else:
                        assert '已在清单' in after['shown']
                        stats['已有'] += 1
                if '分享' in b['command']:
                    stats['分享'] += 1
                stats[f'{len(path)}击'] += 1
                rows.append((slug, key, b['to'], '手输' if b['manual'] else '按钮', b['label'], b['command'],
                             after['shown'], *paths, len(path), b['command'], summary))
            for label, value, _ in before['external']:
                stats['外部'] += 1
                assert value in {t for _, t in g['keyboard']} and value in plain['onebot']
                rows.append((slug, key, '外部', '外部指令', label, value, label, value, value, 1, value,
                             '适配器出口和路由核验，未请求真实上游'))
    assert [stats[k] for k in ('回复', '原键盘', '原可点', '原手输', '加入清单', '分享', '外部')] == [
        1295, 6178, 738, 470, 157, 122, 179]
    with output.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(('旅程', '页', '去向', '0.52.1', '原操作', '原指令', '0.52.2 操作', '群聊', '私聊',
                         '点击数', 'OneBot 文字', '合成回复摘要'))
        writer.writerows(rows)
    print(dict(stats + differences))


async def commands(source, destination):
    from test_r2c_commands import Conversation, WEEK
    from experience_buttons import Channel
    from taiko_bot.makina import service
    case = Conversation('test_empty_pages_and_the_menu_offer_an_independent_path')
    await case.asyncSetUp()
    try:
        w = case.w
        w.fx.offer(w.cards)
        w.deliver()
        await w.reply('makina')
        w.practice(1, 2, 10, high_score=945000)
        await w.reply('makina 结算')
        w.now += 53 * WEEK
        channel = Channel('group')
        lines = []
        async def ask(text, key):
            received = []
            async def send(reply, verify):
                await channel.post(reply, verify)
                received.append(reply)
            await service.handle_text(w.fx.actor, text, w.fx.reader, w.engine, None, clock=lambda: w.now,
                                      send_rendered=send, **channel.event(text, key))
            reply, = received
            return reply
        with source.open() as f:
            for n, row in enumerate(csv.DictReader(f, delimiter='\t'), 1):
                text = row['命令']
                reply = await ask(text, n)
                if '进度待更新' in reply.text:
                    await ask(dict(channel.buttons)['更新进度'], 'sync' + str(n))
                    reply = await ask(text, 'back' + str(n))
                assert reply.text.strip() and channel.buttons, text
                links = '｜'.join(f'{a} → {b}' for a, b in channel.buttons)
                lines.append((text, row['页面'], reply.text.splitlines()[0], links))
        assert len(lines) == 405
        with destination.open('w', newline='') as stream:
            writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
            writer.writerow(('原指令', '页面', '回复首行', '0.52.2 实际 QQ 键盘'))
            writer.writerows(lines)
        print(len(lines), 'commands')
    finally:
        case.doCleanups()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--compare', nargs=5, type=Path)
    parser.add_argument('--commands', nargs=2, type=Path)
    args = parser.parse_args()
    if args.compare:
        compare(*args.compare)
    if args.commands:
        asyncio.run(commands(*args.commands))
