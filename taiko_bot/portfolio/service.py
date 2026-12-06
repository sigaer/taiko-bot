"""One private RecommendationBatch query against an identified score Publication."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys

from .acceptance import digest
from .batch import BatchStore
from .inputs import shelf


def calculate(root, player, publication, fingerprint, current, songs, observed_at):
    request = dict(root=str(root),player=player,publication=publication,fingerprint=fingerprint,
                   current=current,songs=str(songs),observed_at=observed_at)
    # Use the same candidate package as this host, even when running from a source checkout.
    code_root = Path(__file__).resolve().parents[2]
    loader = ("import runpy,sys;sys.path.insert(0,sys.argv[1]);"
              "runpy.run_module('taiko_bot.portfolio.worker',run_name='__main__')")
    # Calculations change the fixed-IPS Core policy only inside their own interpreter.
    # Limit simultaneous cold starts across the center Bot's users and processes.
    fd = os.open(Path(root)/'calculation.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'rb') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        result = subprocess.run([sys.executable,'-I','-B','-c',loader,str(code_root)],
                                input=json.dumps(request,ensure_ascii=False).encode(),stdout=subprocess.PIPE,
                                check=True,timeout=900)
    return json.loads(result.stdout)


def query(root, player, publication, current, songs, observed_at, operation='query', verify=None, previous_families=()):
    store = BatchStore(root,player)
    if operation=='publication' and store.cursor() is None:
        return None
    fingerprint = digest(current)
    def build():
        return calculate(root,player,publication['commitId'],fingerprint,current,songs,observed_at)
    return store.query(publication['commitId'],fingerprint,current,build,operation=operation,
                       sequence=publication['sequence'],eligible=shelf(songs),verify=verify,previous_families=previous_families)
