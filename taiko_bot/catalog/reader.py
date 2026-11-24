"""Lightweight read adapter: verifies bytes, never evaluates release policies."""
from __future__ import annotations
import hashlib
import json
import os
import re
import inspect
from datetime import datetime,timezone
from threading import Lock
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from contextvars import ContextVar
from contextlib import contextmanager
from functools import wraps

_pinned=ContextVar('catalog_authority_view',default=None)
_consumer_versions={}
_consumer_lock=Lock()

def consumer_versions():
    with _consumer_lock:return list(_consumer_versions.values())

def _report_consumer(function,scope):
    if scope.view is None:return
    name=function.__module__+'.'+function.__qualname__
    with _consumer_lock:
        _consumer_versions[name]={'consumer':name,**scope.view.report(),'observedAt':datetime.now(timezone.utc).isoformat()}

@dataclass
class _Scope:
    view: View | None = None

@contextmanager
def catalog_scope(*,lazy=False):
    current=_pinned.get()
    if current is not None:
        yield current if lazy else capture();return
    scope=_Scope();token=_pinned.set(scope)
    try: yield scope if lazy else capture()
    finally: _pinned.reset(token)

def with_catalog(function):
    if inspect.iscoroutinefunction(function):
        @wraps(function)
        async def wrapped(*args,**kwargs):
            with catalog_scope(lazy=True) as scope:
                try:return await function(*args,**kwargs)
                finally:_report_consumer(function,scope)
    else:
        @wraps(function)
        def wrapped(*args,**kwargs):
            with catalog_scope(lazy=True) as scope:
                try:return function(*args,**kwargs)
                finally:_report_consumer(function,scope)
    # NoneBot resolves annotations against the callable's globals. Freeze the
    # original typed signature before wrapping, so DI retains its own symbols.
    try:wrapped.__signature__=inspect.signature(function,eval_str=True)
    except (NameError,TypeError):
        from nonebot.dependencies.utils import get_typed_signature
        wrapped.__signature__=get_typed_signature(function)
    return wrapped

class CatalogUnavailable(ValueError):
    pass

def default_root():
    from taiko_bot.settings import get_settings
    runtime=os.environ.get('TAIKO_RUNTIME_ROOT') or os.environ.get('TAIKO_CENTER_ROOT') or os.environ.get('TAIKO_OFFLINE_ROOT')
    return Path(os.environ.get('TAIKO_CATALOG_ROOT') or (Path(runtime)/'catalog' if runtime else get_settings().root_dir/'catalog'))

def read_revision(root, revision):
    if not re.fullmatch('[0-9a-f]{64}',str(revision)): raise CatalogUnavailable('INVALID_REVISION')
    directory=Path(root)/'revisions'/revision
    try:
        manifest=json.loads((directory/'manifest.json').read_bytes())
        body=(directory/'catalog.json').read_bytes()
        if hashlib.sha256(body).hexdigest()!=manifest['sha256'] or len(body)!=manifest['bytes']:
            raise CatalogUnavailable('SNAPSHOT_HASH_MISMATCH')
        snapshot=json.loads(body)
        if (snapshot['schemaVersion']!=1 or snapshot['policyVersion']!='wahlap-cn-1'
                or snapshot['catalogRevision']!=revision or manifest['catalogRevision']!=revision):
            raise CatalogUnavailable('UNSUPPORTED_OR_MIXED_REVISION')
        return snapshot,manifest
    except (OSError,KeyError,ValueError) as error:
        raise CatalogUnavailable('CATALOG_UNAVAILABLE: '+str(type(error).__name__)) from error

@lru_cache(maxsize=3)
def _load(root, revision, digest):
    snapshot,manifest=read_revision(root,revision)
    if manifest['sha256']!=digest: raise CatalogUnavailable('ACTIVATION_HASH_MISMATCH')
    return snapshot

@dataclass(frozen=True)
class View:
    data: dict
    health: dict
    @property
    def revision(self): return self.data['catalogRevision']
    @property
    def policy_version(self): return self.data['policyVersion']
    def report(self):
        return {**self.health,'catalogRevision':self.revision,'policyVersion':self.policy_version}
    def chart_keys(self, policy='cn_current_playable', *, profile=None, feature=None):
        result=set()
        for row in self.data['charts'].values():
            decision=row['policies'][policy]
            if profile is not None: decision=decision.get(profile,{})
            if feature is not None: decision=decision.get(feature,{})
            if decision.get('eligible') is True:result.add((row['sourceSongId'],row['difficulty']))
        return result
    def song_ids(self):
        return {int(s['id']) for s in self.data['songs'] if s['catalog']['cnRelease']=='LISTED'}

def capture(root=None):
    pinned=_pinned.get()
    if pinned is not None and pinned.view is not None:return pinned.view
    root=Path(root) if root is not None else default_root()
    try:
        requested=os.environ.get('TAIKO_CATALOG_REVISION')
        if requested and not re.fullmatch('[0-9a-f]{64}',requested):raise CatalogUnavailable('INVALID_REQUESTED_REVISION')
        pointer=json.loads((root/'revisions'/requested/'manifest.json').read_bytes()) if requested and re.fullmatch('[0-9a-f]{64}',requested) else json.loads((root/'active.json').read_bytes())
        data=_load(str(root),pointer['catalogRevision'],pointer['sha256'])
        try: health=json.loads((root/'fetch-status.json').read_bytes())
        except OSError: health={'state':'stale','reason':'FETCH_HEALTH_MISSING'}
        # Freshness must never claim a different generation is active.
        if health.get('catalogRevision',data['catalogRevision'])!=data['catalogRevision']:
            health={'state':'stale','reason':'FETCH_HEALTH_REVISION_MISMATCH'}
        view=View(data,health)
        if pinned is not None:pinned.view=view
        return view
    except (OSError,KeyError,ValueError) as error:
        raise CatalogUnavailable('CN catalog authority unavailable') from error

def project_song_rows(rows=None, *, view=None):
    """The legacy parameter supplies metadata only; it never supplies CN state."""
    return (view or capture()).data['songs']

def source_aliases():
    return capture().data['searchAliases']

def song_index():
    return {int(row['id']):row for row in project_song_rows()}

def row_policy(song, policy, difficulty=None, *, profile='ordinary'):
    catalog=(song or {}).get('catalog',{})
    if policy=='cn_current_playable': return difficulty in catalog.get('cnCurrentPlayable',[]) if difficulty else catalog.get('cnRelease')=='LISTED'
    if policy=='recommendation_eligible': return difficulty in catalog.get('recommendationEligible',{}).get(profile,[])
    if policy=='historical_score': return catalog.get('historicalScore',True) is True
    if policy=='catalog_display': return catalog.get('catalogDisplay',False) is True
    raise ValueError('POLICY_REQUIRES_CHART_VIEW')
