"""Finalize and verify aggregate-only outputs after the production scan."""
import ast
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from r14.common import config_snapshot, write_json
from r14.disclosure import finalize
import build_r14_reports

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'reports/makina/r1.4'


def main():
    # Syntax-check without emitting bytecode outside the controlled output.
    sources=list((ROOT/'scripts/makina/r14').glob('*.py'))+[
        ROOT/'scripts/makina'/name for name in ('population_balance_audit.py','simulate_r14_population.py',
        'build_r14_reports.py','finalize_r14.py','check_r14.py')]+[ROOT/'tests/makina/test_r14_audit.py']
    for file in sources:
        ast.parse(file.read_text(),filename=str(file))
    # Recheck the unchanged public catalog and add non-player shelf summaries.
    from r14.common import runtime_environment
    from r14.supply import catalog as read_catalog
    songs=runtime_environment()['songs']
    saved_catalog=json.loads((OUT/'r1.4-catalog.json').read_text())
    public_catalog,_=read_catalog(songs)
    assert saved_catalog['files']==public_catalog['files'],'public catalog changed during audit'
    public_catalog['recommendation_supply']=saved_catalog['recommendation_supply']
    write_json(OUT,'r1.4-catalog.json',public_catalog)
    finalize(OUT)
    first={p.name:p.read_bytes() for p in OUT.glob('*.json') if p.name not in ('r1.4-verification.json','r1.4-decisions.json')}
    finalize(OUT)
    assert all((OUT/k).read_bytes()==v for k,v in first.items()),'disclosure finalization not idempotent'
    build_r14_reports.main()
    pop=json.loads((OUT/'r1.4-population.json').read_text())
    assert pop['complete_scan'] and pop['visited_principals']==pop['principal_snapshot_count']
    original=json.loads((OUT/'r1.4-config.json').read_text())
    current=config_snapshot(ROOT)
    assert original==current,'installed config changed during audit'
    catalog=json.loads((OUT/'r1.4-catalog.json').read_text())
    assert all(sha256((songs/name).read_bytes()).hexdigest()==value
               for name,value in catalog['files'].items()),'public catalog changed during audit'
    forbidden={'player_id','principal','qq','publication_id','fingerprint','actionId','batchId','raw_chart','baseline','observation'}
    def check(value):
        if isinstance(value,dict):
            assert not forbidden.intersection(value),'forbidden private field'
            for key,item in value.items():
                if key in ('n','yes','no_or_unconfirmed','players','population','engaged'):
                    assert not isinstance(item,int) or item==0 or item>=10,'small count disclosed'
                check(item)
        elif isinstance(value,list):
            for item in value:
                check(item)
    for file in OUT.glob('r1.4-*.json'):
        if file.name!='r1.4-config.json':
            check(json.loads(file.read_text()))
    service={}
    for key in ('MainPID','ActiveState'):
        service[key]=subprocess.check_output(['systemctl','show','taiko-bot.service','-p',key,'--value'],text=True).strip()
    assert service=={'MainPID':'2858274','ActiveState':'active'},'production service state changed'
    result=dict(complete_population_scan=True,all_required_artifacts=True,
        no_identifier_fields=True,small_count_gate=True,disclosure_idempotent=True,
        installed_config_unchanged=True,production_service_still_active_same_pid=True,
        catalog_files_unchanged_at_final_verification=True,
        audited_version=current['version'],syntax_files=len(sources),
        script_sha256={str(p.relative_to(ROOT)):sha256(p.read_bytes()).hexdigest() for p in sources},
        safety='MySQL readonly; SQLite ro+query_only; read-only Publication leases; filesystem write fence; no deployment',
        qa='See r1.4-validation.md for bounded synthetic test evidence')
    write_json(OUT,'r1.4-verification.json',result)
    print(json.dumps(dict(verification='PASS',syntax_files=len(sources),service_unchanged=True)))

if __name__=='__main__':
    main()
