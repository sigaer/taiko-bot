"""Search indexes over a captured immutable Catalog Authority generation."""
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Lock
from taiko_application.query import SongQueryContext,query_music
from taiko_application.query.song_index import build_song_index
from taiko_bot.catalog.reader import capture,catalog_scope

@dataclass(frozen=True)
class CatalogSnapshot:
    key: tuple
    revision: str
    policy_version: str
    index: object
    def query(self,text,similarity,**options):
        return query_music(SongQueryContext(songs=(),aliases=(),groups_by_id={},groups_by_title={},
            similarity=similarity,query=text,index=self.index,**options))
    def report(self):
        return {'catalogRevision':self.revision,'policyVersion':self.policy_version}

class CatalogStore:
    def __init__(self):
        self._snapshot=None
        self._lock=Lock()
        self.loads=0
        self.failures=0
    def get(self,songs_path,aliases_path,profile):
        view=capture()
        key=(profile,view.revision,view.policy_version)
        with self._lock:
            if self._snapshot and self._snapshot.key==key:return self._snapshot
            songs=[row for row in view.data['songs'] if row['catalog']['catalogDisplay']]
            index=build_song_index(songs,view.data['searchAliases'],collapse_versions=profile=='center')
            self._snapshot=CatalogSnapshot(key,view.revision,view.policy_version,index)
            self.loads+=1
            return self._snapshot

_store=CatalogStore()
def get_snapshot(*,profile=None):
    from . import config
    return _store.get(None,None,profile or config.profile())

@contextmanager
def catalog_request():
    with catalog_scope():yield
