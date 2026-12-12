"""Synthetic native replay including progress, reward ledger, two images and next sheet preparation."""
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
import argparse
import json
import os
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/'tests/makina'), str(ROOT/'packages/taiko-application/src')]

from experience import World
from taiko_bot.makina.held_progress import read
from taiko_bot.makina.service import settle_for_sheet, sync_sheet_delivery
from taiko_bot.makina.sheet_delivery import prepare
from taiko_bot.portfolio import policy, service
from taiko_bot.portfolio.presentation import project_bot, project_held, render_image
from taiko_bot.portfolio.publications import catch_up, prepare_latest


def run(assets):
    root = Path(os.environ['QA_RUN_TMPDIR']) / 'native-timing'
    root.mkdir()
    world = World(root, delivered=False, spare=True)
    fx = world.fx
    os.environ['TAIKO_MAKINA_STATE'] = str(world.path.parent)
    os.environ['TAIKO_RECOMMENDATION_POLICY'] = policy.LEGACY
    world.rows.extend(dict(world.rows[0], song_no=i) for i in range(23, 1470))
    world.publish(world.now - 10)
    frozen = fx.offer([dict(a, status='已通关', currentScore=820000) for a in world.pool(spare=True)])
    world.deliver()
    owner = fx.reader, fx.actor, fx.player, world.engine
    sync_sheet_delivery(*owner, world.now)
    args = fx.batches, fx.userdata, fx.songs, fx.player
    times = {}

    def show(*, paid=None):
        held = fx.store.held_sheet()
        ids = [a['actionId'] for a in held['displayActions']]
        with fx.reader.grant(fx.actor) as grant:
            progress = read(grant, world.path, held['batchId'], ids, world.now)
        sheet = project_held(held, progress, settlement=paid is not None, paid=paid or ())
        assert len(render_image(sheet, assets=assets)) > 1000
        return held, progress

    def measure():
        start = perf_counter()
        show()
        return round(perf_counter() - start, 4)

    show()  # Warm the long-running Bot renderer.
    times['held'] = [measure() for _ in range(3)]
    for _ in range(5):
        world.play()
    with patch.object(service, 'calculate', return_value=frozen) as calculate:
        latest = catch_up(*args)
        assert not calculate.called
        times['progress'] = [measure() for _ in range(3)]
        assert prepare_latest(*args, latest)
        with sqlite3.connect(world.path) as db:
            assert db.execute('SELECT count(*) FROM reward').fetchone()[0] == 0
        start = perf_counter()
        paid = settle_for_sheet(*owner, world.now)
        assert paid
        held, progress = show(paid=paid)
        assert any(v['state'] == 'achieved' for v in progress.values())
        catch_up(*args, through=fx.publication['sequence'])
        rotated = service.query(fx.batches, fx.player, fx.publication, fx.current, fx.songs, world.now,
                                'rotate', previous_families={a['family'] for a in held['displayActions']})
        sheet = project_bot(rotated)
        assert len(render_image(sheet, assets=assets)) > 1000
        with fx.reader.grant(fx.actor) as grant:
            prepare(grant, rotated['batchId'], sheet.action_ids)
        times['rotation'] = round(perf_counter() - start, 4)
        assert calculate.call_count == 1 and fx.store.held_sheet() == held
    print(json.dumps(dict(scores=len(world.rows), cards=len(held['displayActions']),
                          seconds=times, calculations=calculate.call_count)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('assets', type=Path)
    run(parser.parse_args().assets)
