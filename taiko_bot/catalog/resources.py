"""Validate analysis sidecars against current raw bytes, isolating every file."""
import hashlib
import os
from pathlib import Path
from copy import deepcopy
from .policies import FEATURES

def validate_coverage(metadata,coverage,runtime_root):
    output={};observed={};runtime_root=Path(runtime_root)
    for song in metadata:
        sid=int(song['id']);reference=song.get('tja_path')
        base=runtime_root/'assets/catalog_sources/ourtaiko' if song.get('resource_source')=='ourtaiko' else Path(os.environ.get('TAIKO_ESE_ROOT','/home/sigaer/git/ESE_autosync'))
        identity=(str(base),str(reference))
        if identity not in observed:
            status='MISSING';digest=None;diagnostic='RAW_UNAVAILABLE'
            try:
                if not reference:raise FileNotFoundError()
                path=(base/str(reference)).resolve()
                if not path.is_relative_to(base.resolve()):raise ValueError('PATH_OUTSIDE_RESOURCE_ROOT')
                before=path.stat()
                if before.st_size>2*1024*1024:raise ValueError('RAW_SIZE_LIMIT')
                with path.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
                after=path.stat()
                if (before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns):raise ValueError('RAW_CHANGED_DURING_HASH')
                status='AVAILABLE';diagnostic=None
            except (OSError,ValueError) as error:
                diagnostic=type(error).__name__ if isinstance(error,OSError) else str(error)
            observed[identity]=(status,digest,diagnostic)
        status,digest,diagnostic=observed[identity]
        for difficulty in range(1,6):
            key=f'{sid}:{difficulty}';row=deepcopy(coverage.get(key,{})) if isinstance(coverage,dict) else {}
            if not isinstance(row,dict):row={}
            if status!='AVAILABLE' or digest!=row.get('sourceHash'):
                row.update(rawAvailability=status,sourceHash=digest,parserStatus='UNAVAILABLE',parserVersion=None,
                    features={name:'UNAVAILABLE' for name in FEATURES},
                    diagnostics=[diagnostic or 'SOURCE_HASH_CHANGED_OR_NOT_PARSED'])
            output[key]=row
    return output
