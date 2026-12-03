"""Actual 0.34.0/new interpreter round trip over one temporary MAKI ledger."""
import json
import os
from pathlib import Path
import subprocess
import sys


def child(mode, path):
    if mode == 'upgrade':
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from taiko_bot.makina.ledger import Ledger, encode
    from taiko_bot.makina.collection import holdings, available_sand
    from taiko_bot.makina.collection_projection import project_collection
    from taiko_bot.makina.collection_catalog import TITLES
    from taiko_bot.makina.memories import album
    with Ledger(path).transaction() as c:
        if mode == 'initialize':
            c.execute("INSERT INTO player VALUES('synthetic',1,'{}','{}')")
            c.execute("INSERT INTO profile VALUES('synthetic',80,100,4)")
            c.execute("INSERT INTO cycle VALUES('synthetic',1,2,3,'{}','{}','{}',0,NULL)")
            c.execute("INSERT INTO reward(player,week,kind,entitlement,exp,sand,bond,at,reason,reference,"
                      "rule_version,normalization_version) VALUES('synthetic',1,'WeeklyTier','4',80,100,4,1,'','','','')")
            c.execute("INSERT INTO purchase VALUES(1,'synthetic','first_explorer',60,'1.0',1,'purchase/1')")
            c.execute("INSERT INTO inventory_entitlement VALUES('synthetic','first_explorer',1,'purchase/1')")
            c.execute("INSERT INTO growth_memory VALUES('synthetic','purchase',1,'','first_explorer')")
            c.execute("INSERT INTO mission(player,week,spec,status,baseline) VALUES('synthetic',1,'{}','accepted','immutable')")
            assert len(TITLES) == 17
        elif mode == 'upgrade':
            from taiko_bot.makina.legacy import _grant_milestones
            snap = dict(publication='synthetic',fingerprint='synthetic',authoritative=True,
                        metrics=dict.fromkeys(('charts','songs','clear','fc','df'),600),
                        coverage=dict.fromkeys(('charts','songs','clear','fc','df'),'lower_bound'))
            c.execute('INSERT INTO legacy_profile VALUES(?,?,?,?,?,?)',
                      ('synthetic','r1_3_adoption',100,encode(snap),encode(snap),'1.0'))
            _grant_milestones(c,'synthetic',snap,100,'legacy_baseline')
            c.execute("INSERT INTO equipped_title VALUES('synthetic','legacy_library_collector')")
            c.execute("INSERT INTO growth_memory VALUES('synthetic','equip',100,'','legacy_library_collector')")
            assert len(TITLES) == 22
        inventory, equipped = holdings(c,'synthetic')
        view = project_collection(dict(inventory=inventory,equipped=equipped,memories=album(c,'synthetic')), {})
        assert len(view.memories) == (1 if mode == 'initialize' else 2)
        assert tuple(c.execute('SELECT exp,sand,bond FROM profile').fetchone()) == (80,100,4)
        assert available_sand(c,'synthetic') == 40
        assert c.execute('PRAGMA user_version').fetchone()[0] == 1
        assert c.execute('PRAGMA application_id').fetchone()[0] == 0x4D414B49
        assert c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
        if mode != 'initialize':
            assert equipped == 'legacy_library_collector'
            assert len(inventory) == 6
            assert c.execute('SELECT COUNT(*) FROM legacy_profile').fetchone()[0] == 1
            assert c.execute('SELECT COUNT(*) FROM legacy_milestone').fetchone()[0] == 29
        return {table:[tuple(r) for r in c.execute(f'SELECT * FROM {table} ORDER BY 1')]
                for table in ('profile','reward','purchase','mission','growth_memory','inventory_entitlement',
                              'equipped_title','legacy_profile','legacy_milestone') if mode != 'initialize'}


def main():
    if not os.environ.get('QA_RUN_ID'):
        raise SystemExit('Run through the memory QA vault')
    if len(sys.argv) > 2 and sys.argv[1] == '--child':
        print(json.dumps(child(sys.argv[2],sys.argv[3]), sort_keys=True))
        return
    path = str(Path(os.environ['QA_RUN_TMPDIR'], 'rollback.sqlite'))
    script = str(Path(__file__).resolve())
    old = '/opt/taiko-bot/releases/0.34.0/bin/python'
    new = sys.argv[1] if len(sys.argv) > 1 else sys.executable
    def run(interpreter, mode):
        result = subprocess.run([interpreter,'-I','-B',script,'--child',mode,path],
                                check=True,capture_output=True,text=True)
        return json.loads(result.stdout)
    run(old,'initialize')
    upgraded = run(new,'upgrade')
    assert run(old,'read') == upgraded
    assert run(new,'read') == upgraded
    print('Actual 0.34.0 -> R1.3 -> 0.34.0 -> R1.3: assets, memories, baseline, milestones and equipped title preserved')


if __name__ == '__main__':
    main()
