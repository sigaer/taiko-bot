"""Central producer integration. Missing analysis inputs degrade features only."""
import hashlib
import json
from pathlib import Path
from .builder import build
from .cli import model_inputs
from .reader import capture,CatalogUnavailable
from .storage import install,activate,mark_failed

def refresh(root, authority):
    root=Path(root);directory=root/'catalog'
    from .storage import previous_snapshot
    try:previous=previous_snapshot(directory)
    except (OSError,ValueError,KeyError):
        mark_failed(directory,'PREVIOUS_SNAPSHOT_INVALID');raise
    manifest=[]
    def optional(name, fallback):
        path=root/'songs'/name
        try:
            body=path.read_bytes();value=json.loads(body)
            manifest.append({'name':name,'sha256':hashlib.sha256(body).hexdigest(),'bytes':len(body),'role':'metadata-only'})
            return value
        except (OSError,ValueError):
            manifest.append({'name':name,'status':'UNAVAILABLE','role':'metadata-only'})
            return fallback
    try:
        metadata=optional('song_data.json',None)
        if not isinstance(metadata,list):raise ValueError('METADATA_INVALID')
        rating=optional('rating_structured_with_ids.json',{})
        scoreline=optional('taiko_goku_onis.json',[]);aliases=optional('song_alias.json',[])
        position_reference=optional('cn_song_positions.json',None)
        # Coverage is an independently produced, hash-bound sidecar. A broken
        # sidecar never prevents catalog activation; no features are invented.
        coverage=optional('chart_feature_coverage.json',{})
        from .resources import validate_coverage
        coverage=validate_coverage(metadata,coverage,root)
        from .provenance import builder_identity
        snapshot=build(authority,metadata,model_keys=model_inputs(rating,scoreline),coverage=coverage,
            position_reference=position_reference,search_aliases=aliases,source_manifest=manifest,previous=previous,builder_identity=builder_identity())
        result=install(directory,snapshot);activate(directory,result['catalogRevision']);return result
    except Exception:
        mark_failed(directory,'BUILDER_INPUT_INVALID');raise
