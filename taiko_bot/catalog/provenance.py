"""Installed Builder code identity, with no secrets or machine-specific paths."""
import hashlib
import json
import os
from importlib.metadata import version
from pathlib import Path

def archive_pages(pages,root):
    """Preserve exact raw bytes privately; no credentials or writable projections."""
    root=Path(root);root.mkdir(mode=0o700,parents=True,exist_ok=True)
    manifest=[]
    for page in pages:
        body=page['raw'];digest=hashlib.sha256(body).hexdigest()
        if digest!=page['sha256'] or len(body)!=page['bytes']:raise ValueError('SOURCE_HASH_MISMATCH')
        path=root/(digest+'.json')
        if path.exists():
            if path.read_bytes()!=body:raise ValueError('SOURCE_OBJECT_COLLISION')
        else:
            with path.open('xb') as stream:
                os.fchmod(stream.fileno(),0o400);stream.write(body);stream.flush();os.fsync(stream.fileno())
        manifest.append({key:page[key] for key in ['query','httpStatus','sha256','bytes','fetchedAt']})
    body=json.dumps(manifest,sort_keys=True,separators=(',',':')).encode()
    path=root/('manifest-'+hashlib.sha256(body).hexdigest()+'.json')
    if not path.exists():
        with path.open('xb') as stream:
            os.fchmod(stream.fileno(),0o400);stream.write(body);stream.flush();os.fsync(stream.fileno())
    return manifest

def builder_identity():
    digest=hashlib.sha256()
    files={}
    for path in sorted(Path(__file__).parent.glob('*.py')):
        data=path.read_bytes();files[path.name]=hashlib.sha256(data).hexdigest()
        digest.update(path.name.encode()+b'\0'+data+b'\0')
    return {'package':'taiko-bot','version':version('taiko-bot'),
        'codeSha256':digest.hexdigest(),'files':files}
