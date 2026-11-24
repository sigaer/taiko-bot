"""Receive a central snapshot. Never rebuild eligibility in a remote Bot."""
import hashlib
import json
from .reader import CatalogUnavailable,read_revision
from .storage import install,activate,mark_failed

MAX_SNAPSHOT_BYTES=64*1024*1024

def sync_catalog(client, spec, root):
    try:
        if not isinstance(spec,dict) or not spec.get('url') or not spec.get('sha256'):
            raise CatalogUnavailable('REMOTE_MANIFEST_MISSING_CATALOG')
        chunks=[];size=0
        with client.stream('GET',spec['url']) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes(65536):
                size+=len(chunk)
                if size>MAX_SNAPSHOT_BYTES:raise CatalogUnavailable('REMOTE_SIZE_LIMIT')
                chunks.append(chunk)
        body=b''.join(chunks)
        if size!=spec['bytes'] or hashlib.sha256(body).hexdigest()!=spec['sha256']:
            raise CatalogUnavailable('REMOTE_HASH_MISMATCH')
        snapshot=json.loads(body)
        if (snapshot['catalogRevision']!=spec['catalogRevision'] or snapshot['policyVersion']!=spec['policyVersion']
            or snapshot['schemaVersion']!=1 or snapshot['sourceManifest'][0]['complete'] is not True):
            raise CatalogUnavailable('REMOTE_REVISION_MISMATCH')
        manifest=install(root,snapshot)
        read_revision(root,manifest['catalogRevision'])
        activate(root,manifest['catalogRevision'])
        if spec.get('state')!='fresh':mark_failed(root,'UPSTREAM_STALE')
        return manifest
    except Exception:
        mark_failed(root,'REMOTE_CATALOG_INCOMPLETE')
        raise
