"""Immutable, hashed snapshots and atomic activation/rollback in an owned root."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import tempfile
import re
from datetime import datetime,timezone
from .wahlap import canonical_bytes

def _atomic(path, content):
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix='.'+path.name+'-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(content);stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,path)
        directory=os.open(path.parent,os.O_DIRECTORY)
        try: os.fsync(directory)
        finally: os.close(directory)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)

def install(root, snapshot):
    root = Path(root); root.mkdir(parents=True,exist_ok=True)
    revision = snapshot['catalogRevision']
    if not re.fullmatch('[0-9a-f]{64}',str(revision)) or snapshot.get('schemaVersion')!=1 or snapshot.get('policyVersion')!='wahlap-cn-1':
        raise ValueError('INVALID_SNAPSHOT_CONTRACT')
    content = canonical_bytes(snapshot); digest=hashlib.sha256(content).hexdigest()
    directory = root/'revisions'/revision; directory.mkdir(parents=True,exist_ok=True)
    path=directory/'catalog.json'
    if path.exists():
        if path.read_bytes()!=content: raise ValueError('IMMUTABLE_REVISION_COLLISION')
    else:
        # Never hardlink to a mutable projection.
        _atomic(path,content);path.chmod(0o444)
    manifest={'catalogRevision':revision,'policyVersion':snapshot['policyVersion'],
        'schemaVersion':snapshot['schemaVersion'],'sha256':digest,'bytes':len(content)}
    manifest_path=directory/'manifest.json'
    if not manifest_path.exists(): _atomic(manifest_path,canonical_bytes(manifest));manifest_path.chmod(0o444)
    elif json.loads(manifest_path.read_bytes()) != manifest: raise ValueError('MANIFEST_COLLISION')
    return manifest

def activate(root, revision, *, action='activate'):
    from .reader import read_revision
    root=Path(root); snapshot,manifest=read_revision(root,revision)
    previous=json.loads((root/'active.json').read_bytes())['catalogRevision'] if (root/'active.json').exists() else None
    _atomic(root/'active.json',canonical_bytes(manifest))
    _atomic(root/'fetch-status.json',canonical_bytes({'state':'fresh','catalogRevision':revision,
        'lastSuccess':snapshot['sourceManifest'][0]['fetchedAt']}))
    with (root/'activation.jsonl').open('ab') as journal:
        journal.write(canonical_bytes({'action':action,'previous':previous,'catalogRevision':revision,
            'at':datetime.now(timezone.utc).isoformat()})+b'\n');journal.flush();os.fsync(journal.fileno())

def rollback(root, revision):
    activate(root,revision,action='rollback')

def mark_failed(root, reason):
    """A failure changes health only; the last good activation stays intact."""
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    _atomic(root/'fetch-status.json',canonical_bytes({'state':'stale','complete':False,'reason':reason}))


def previous_snapshot(root):
    """Only an absent first activation permits a new identity universe."""
    from .reader import read_revision,CatalogUnavailable
    path=Path(root)/'active.json'
    try:pointer=json.loads(path.read_bytes())
    except FileNotFoundError:return None
    snapshot,manifest=read_revision(root,pointer['catalogRevision'])
    if pointer!=manifest:raise CatalogUnavailable('PREVIOUS_ACTIVATION_MISMATCH')
    return snapshot
