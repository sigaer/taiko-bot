"""Rollback rehearsal: this release, then an earlier one on the same ledger, then this release again.

Put the earlier release beside the code first: git archive <commit> | tar -x -C old/
Synthetic account only. Prints what each release shows and the ledger totals.
"""
import asyncio
import os
from pathlib import Path
import shutil
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[2]
TABLES = ('reward', 'practice_event', 'personal_memory', 'inventory_entitlement', 'makina_review')
EARLIER = ('makina', 'makina 羁绊', 'makina 任务', 'makina 背包', 'makina 商店', 'makina 历史', 'makina 成就',
           'makina 共同经历')
AGAIN = ('makina 结算', 'makina', 'makina 羁绊', 'makina 个人回忆', 'makina 衣橱', 'makina 回信', 'makina 清单')


def use(tree):
    """Import the project again, from TREE only."""
    for name, module in list(sys.modules.items()):
        path = getattr(module, '__file__', None) or ''
        if name != '__main__' and (name.split('.')[0] == 'taiko_bot' or
                                   path.startswith(str(ROOT)) and 'site-packages' not in path):
            del sys.modules[name]
    sys.path[:] = [path for path in sys.path if not path.startswith(str(ROOT)) or 'site-packages' in path]
    sys.path[:0] = [str(tree), str(tree / 'packages/taiko-application/src'), str(tree / 'tests/makina')]


def totals(path):
    conn = sqlite3.connect(path)
    try:
        found = {table: conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table in TABLES}
        found['exp, sand, bond'] = conn.execute('SELECT sum(exp),sum(sand),sum(bond) FROM reward').fetchone()
        return found
    finally:
        conn.close()


async def reopen(previous, root, commands, now):
    from experience import World, iso
    from taiko_bot.makina.engine import GrowthEngine
    from taiko_bot.makina.service import handle_text
    from test_native import NativeFixture
    import taiko_bot.makina as code
    print('\ncode from', Path(list(code.__path__)[0]).relative_to(ROOT))
    root.mkdir()
    world = World.__new__(World)
    world.fx = NativeFixture(root)
    world.path = world.fx.root / 'makina' / 'growth.sqlite3'
    shutil.copytree(previous.fx.root, root, dirs_exist_ok=True)
    world.fx.publication = previous.fx.publication
    world.engine, world.rows, world.now = GrowthEngine(world.path), previous.rows, now

    async def say(command):
        world.now += 60
        replies = []

        async def receive(reply, verify):
            verify()
            replies.append(reply.text)
        await handle_text(world.fx.actor, command, world.fx.reader, world.engine, None, send_rendered=receive,
                          clock=lambda: world.now)
        return ' / '.join(line for line in replies[0].split('\n')[:4] if line)[:150]

    for command in commands:
        print('  ', command, '->', await say(command))
    row = world.rows[1]
    row.update(stage_cnt=row['stage_cnt'] + 1, clear_cnt=row['clear_cnt'] + 1,
               high_score=min(999000, row['high_score'] + 300), update_datetime=iso(world.now + 30))
    world.now += 60
    world.publish(world.now - 5)
    print('   one more play ->', await say('makina 结算'))
    print('  ', totals(world.path))
    return world


async def main():
    if not (ROOT / 'old/taiko_bot').is_dir():
        raise SystemExit(__doc__)
    base = Path(os.environ['QA_RUN_TMPDIR'])
    use(ROOT)
    from experience_r2b import prepare
    (base / 'first').mkdir()
    world = await prepare(base / 'first', '综合练习', 5)
    print('this release, five weeks:', totals(world.path))
    use(ROOT / 'old')
    world = await reopen(world, base / 'earlier', EARLIER, world.now)
    use(ROOT)
    await reopen(world, base / 'again', AGAIN, world.now + 8 * 86400)


if __name__ == '__main__':
    asyncio.run(main())
