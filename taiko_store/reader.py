"""One captured score view, valid only for the kernel lease that created it."""
from __future__ import annotations

import os
import stat
import json
import re
from contextlib import contextmanager

from .publication import PublicationError, PublicationStore, _directory, _history_name


class ScoreReadView:
    def __init__(self, store, manifest, token, recovered=None):
        self.recovered = recovered or {}
        self.store = store
        self.manifest = manifest
        self.token = token
        self.current_only = store.repository.sealed if store.repository is not None else None

    def _check(self):
        self.store._require_lock()
        if self.store._lease_token is not self.token:
            raise PublicationError("Score view belongs to an expired lease")

    @property
    def publication(self):
        self._check()
        return None if self.manifest is None else {
            "sequence": self.manifest["sequence"], "commitId": self.manifest["commitId"]}

    def parent(self, *, max_metadata_bytes):
        """Open only the immediate verified ancestor of this live managed view."""
        self._check()
        parent_id = (self.manifest or {}).get("previousCommitId")
        if not parent_id:
            return None
        parent = self.store._read_json(self.store.commits / (parent_id + ".json"), limit=max_metadata_bytes)
        self.store._validate_manifest(parent)
        if parent["commitId"] != parent_id or parent["sequence"] + 1 != self.manifest["sequence"]:
            raise PublicationError("Invalid parent publication")
        return ScoreReadView(self.store, parent, self.token)

    def checkpoint(self, sequence, commit_id, current_sha, *, max_metadata_bytes):
        """Reopen a previously observed complete receipt on this leased account.

        Callers must supply all three values from the same trusted observation.
        This is a pinned endpoint for replay, never evidence of adjacency.
        """
        self._check()
        if (not self.manifest or type(sequence) is not int or not 0 <= sequence <= self.manifest['sequence']
                or not isinstance(commit_id, str) or not re.fullmatch('[a-f0-9]{32}', commit_id)
                or not isinstance(current_sha, str) or not re.fullmatch('[a-f0-9]{64}', current_sha)
                or sequence == self.manifest['sequence'] and commit_id != self.manifest['commitId']):
            raise PublicationError("Invalid publication checkpoint")
        receipt = self.store._read_json(self.store.commits / (commit_id + ".json"), limit=max_metadata_bytes)
        self.store._validate_manifest(receipt)
        stored = receipt['files'].get('current', {}).get('sha256')
        if receipt['sequence'] != sequence or receipt['commitId'] != commit_id or not stored:
            raise PublicationError("Publication checkpoint mismatch")
        # SLIM names the live projection and the archived raw object
        # differently. Both names must belong to this source and commit.
        repository = self.store.repository
        if stored != current_sha and not (repository and repository.names_current(commit_id, current_sha)
                                          and repository.names_current(commit_id, stored)):
            raise PublicationError("Publication checkpoint mismatch")
        return ScoreReadView(self.store, receipt, self.token)

    def _legacy_bytes(self, key):
        path = self.store._projection_path(key)
        if key.startswith("history/"):
            # Reject ancestor symlinks before opening a legacy history file.
            _directory(path.parent)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > self.store.max_file_bytes:
                raise PublicationError("Legacy score file is not a bounded plain file")
            raw = source.read(self.store.max_file_bytes + 1)
        if len(raw) > self.store.max_file_bytes:
            raise PublicationError("Legacy score object limit exceeded")
        return raw

    def raw(self, key):
        self._check()
        self.store._projection_path(key)
        if key in self.recovered:
            from da2.score_history import read_bytes
            return read_bytes(self.store.repository, key, self.recovered[key])
        if self.manifest is None:
            if self.current_only is not None and key == "current":
                return self.store.read_object(self.current_only)
            if self.store.repository is not None:
                raise FileNotFoundError("Score absent from PostgreSQL")
            return self._legacy_bytes(key)
        reference = self.manifest["files"].get(key)
        if reference is None:
            raise FileNotFoundError("Score object absent from committed view")
        return self.store.read_object(reference)

    def current_raw(self):
        return self.raw("current")

    def document(self, key="current"):
        self._check()
        if self.store.repository is None or key in self.recovered:
            return json.loads(self.raw(key))
        self.store._projection_path(key)
        if self.current_only is not None and key == "current":
            return self.store.repository.document(self.current_only["sha256"])
        reference = (self.manifest or {}).get("files", {}).get(key)
        if reference is None:
            raise FileNotFoundError("Score absent from PostgreSQL")
        return self.store.repository.document(reference["sha256"])

    def decoded(self, key="current"):
        """Interpret old chart IDs using the current public catalog only.

        raw()/current_raw() retain the original verified bytes, hashes and
        publication lineage. No stored score or history object is rewritten.
        """
        return self.normalize(self.document(key))

    def normalize(self, document):
        """Resolve IDs on an already loaded document without querying it twice."""
        self._check()
        if self.store.repository is not None:
            from taiko_bot.catalog_identity import load_identity_map, normalize_score_payload
            if not hasattr(self, "_catalog_aliases"):
                self._catalog_aliases = load_identity_map(self.store.root.parent / "songs/song_data.json")
            return normalize_score_payload(document, self._catalog_aliases)
        return _normalize(self.store, document)

    def history_documents(self, names):
        """Batch only the visible history of this captured PostgreSQL view."""
        self._check()
        if self.store.repository is None or self.manifest is None or self.recovered:
            raise PublicationError("Batch requires a managed history view")
        files = self.manifest["files"]
        try:
            references = [files["history/" + _history_name(name)] for name in names]
        except KeyError:
            raise PublicationError("History absent from committed view") from None
        documents = self.store.repository.history_documents(references)
        for _ in references:
            self._check()
            yield next(documents)

    def history_raw(self, name):
        return self.raw("history/" + _history_name(name))

    def file_times(self, key):
        """Filesystem metadata only, never a score time or readiness proof.

        Managed bytes verify before their metadata is used. Captured mtime
        preserves legacy fallback ordering, including equal-content files with
        different original mtimes. Captured ctime preserves the old displayed
        filesystem value across adoption/link/recovery/restore, rather than
        turning storage operations into a new score update.
        """
        self._check()
        path = self.store._projection_path(key)
        if self.store.repository is not None:
            if self.current_only is not None and key == "current":
                return {"mtime": self.current_only["mtime"], "ctime": self.current_only["ctime"]}
            if not self.manifest or key not in self.manifest["files"]:
                raise FileNotFoundError("Score absent from PostgreSQL")
            return {"mtime": self.manifest["fileMtimes"][key], "ctime": self.manifest["fileCtimes"][key]}
        if self.manifest is not None:
            reference = self.manifest["files"].get(key)
            if reference is None:
                raise FileNotFoundError("Score object absent from committed view")
            try:
                self.raw(key)
            except OSError:
                raise PublicationError("Canonical score metadata is unavailable") from None
            path = self.store.objects / reference["sha256"]
        elif key.startswith("history/"):
            _directory(path.parent)
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            if self.manifest is not None:
                raise PublicationError("Canonical score metadata is unavailable") from None
            raise
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > self.store.max_file_bytes:
                raise PublicationError("Score metadata is not a bounded plain file")
            return {"mtime": self.manifest.get("fileMtimes", {}).get(key, info.st_mtime)
                    if self.manifest is not None else info.st_mtime,
                    "ctime": self.manifest.get("fileCtimes", {}).get(key, info.st_ctime)
                    if self.manifest is not None else info.st_ctime}
        finally:
            os.close(fd)

    def history_names(self):
        self._check()
        if self.manifest is not None:
            return [key[len("history/"):] for key in self.manifest["files"] if key.startswith("history/")]
        if self.current_only is not None:
            raise PublicationError("History not certified for this source")
        if self.store.repository is not None:
            return []
        directory = self.store.root / self.store.identity
        if not directory.exists():
            return []
        _directory(directory)
        result = []
        for path in directory.iterdir():
            if path.name.startswith("data_") and path.name.endswith(".json"):
                result.append(_history_name(path.name))
                if len(result) > self.store.max_history_files:
                    raise PublicationError("Legacy history file limit exceeded")
        return result


@contextmanager
def score_read_view(root, identity):
    store = PublicationStore(root, str(identity))
    with store.shared():
        yield store.reader()


def _normalize(store, payload):
    from taiko_bot.catalog_identity import load_identity_map, normalize_score_payload
    catalog = store.root.parent / "songs/song_data.json"
    return normalize_score_payload(payload, load_identity_map(catalog))


def read_current_json(root, identity):
    """Decode one current object while its canonical publication lease is held.

    Legacy sources retain sequence-zero reading; a managed source never falls
    back to its compatible projection when the immutable object is absent or
    corrupt. The caller owns root configuration and score interpretation.
    """
    store = PublicationStore(root, str(identity))
    with store.shared():
        if store.repository is not None:
            # Point query only. Avoid building an entire history manifest for
            # current-only callers, including the native score calculators.
            return _normalize(store, store.repository.current_document())
        view = store.reader()
        try:
            return view.decoded()
        except (OSError, UnicodeError, json.JSONDecodeError):
            if view.manifest is not None and "current" in view.manifest["files"]:
                raise PublicationError("Canonical current is unavailable") from None
            raise
