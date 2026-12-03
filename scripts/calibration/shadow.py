"""Owner-operated offline commands. Never import this package in the Bot service."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from contract import PROTOCOL, bounded, canonical, check, decode, digest, read_reviewed
from experiment import evaluate,train
from slate import capture,compare

def save(path,data):
    raw=canonical(data)+b'\n'
    from tempfile import NamedTemporaryFile
    if path.exists():
        check(bounded(path,32<<20)==raw,'locked output differs')
    else:
        with NamedTemporaryFile(dir=path.parent,delete=False) as temp:
            name=Path(temp.name)
            try:
                temp.write(raw);temp.flush();os.fsync(temp.fileno());os.link(name,path)
            finally: name.unlink(missing_ok=True)
    return sha256(raw).hexdigest()

def run(args):
    if args.cmd=='capture':
        return save(args.out,capture(args.state,args.userdata,args.songs,args.player))
    training,sha=read_reviewed(args.training,args.training_receipt,args.reviewer_key,args.source,'train')
    snapshot=decode(bounded(args.snapshot,16<<20))
    check(snapshot['source']==args.source,'wrong snapshot provenance')
    plan={**train(training,sha),'frozenInputSHA256':digest(snapshot)}
    plan_hash=sha256(canonical(plan)+b'\n').hexdigest()
    if args.cmd=='lock':
        return save(args.plan,plan)
    check(decode(bounded(args.plan,65536))==plan and sha256(bounded(args.plan,65536)).hexdigest()==plan_hash,
          'parameters or inputs changed after lock')
    validation,vsha=read_reviewed(args.validation,args.validation_receipt,args.reviewer_key,args.source,'validation',plan_hash)
    variants=[]
    for name in ('M0','M1','M2'):
        slate=compare(snapshot,plan,name)
        scores=evaluate(plan,validation,name)
        q=slate['quality']
        scores['gates'].update(slateReadyNow=q['aCount']>0 and q['readyNowRate']>=.5,
            diversity=q['diversity']==PROTOCOL['gate']['diversity'],noAddedDuplicateTargets=q['duplicateChartGoals']==0)
        passed=all(scores['gates'].values())
        variants.append(dict(**scores,slate=slate,decision='SYNTHETIC_ONLY' if args.source=='synthetic' else
            'AWAIT_OWNER_REVIEW' if passed else 'HOLD'))
    return save(args.out,dict(contract='R25ShadowReview',version=1,source=args.source,planSHA256=plan_hash,
        trainingSHA256=sha,validationSHA256=vsha,studyDigest=plan['studyDigest'],ownerReview='PENDING',
        commonInput={k:v for k,v in snapshot.items() if k!='actions'},variants=variants))

if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    subs=parser.add_subparsers(dest='cmd',required=True)
    cap=subs.add_parser('capture')
    for key in ('state','userdata','songs','out'): cap.add_argument('--'+key,type=Path,required=True)
    cap.add_argument('--player',required=True)
    for cmd in ('lock','evaluate'):
        p=subs.add_parser(cmd)
        for key in ['training','training-receipt','reviewer-key','snapshot','plan']+(['validation','validation-receipt','out'] if cmd=='evaluate' else []):
            p.add_argument('--'+key,type=Path,required=True)
        p.add_argument('--source',required=True,choices=('pilot','synthetic'))
    print(run(parser.parse_args()))
