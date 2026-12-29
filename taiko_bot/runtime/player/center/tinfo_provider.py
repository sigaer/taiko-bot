from ..authority import TinfoDenied, TinfoUnavailable, AuthorizedDelivery
"""Native tinfo preparation. No capability in this module crosses into Application.

Visibility deliberately follows the selected native binding, including u0.
The host alone owns SQL connections, materialization and publication leases.
"""
from contextlib import ExitStack
from hashlib import sha256
import json
import time
from pathlib import Path

from taiko_application.private_input import (
    AuthorizedTarget, PreparedPrivateInput, Provenance, ReadFailure,
)
from taiko_store.publication import PublicationStore, PublicationError
from taiko_store.merged_read import MAX_BYTES, merge_rule_revision
from .bot_binding_authority import normalize_bot_principal
from .binding_snapshot import native_binding, read_selection
from .bot_binding_mutation import _entry
from .materialization import materialize_merged_bind_userdata, MergedBindError
from . import account_selector
from ...request_timing import measured, phase






def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class TinfoHostProvider:
    def __init__(self, *, connection_factory, userdata_root):
        self._connection_factory = connection_factory
        self._root = Path(userdata_root)
        self._deadline = time.monotonic() + 120

    def _remaining(self):
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise TinfoUnavailable()
        return min(remaining, 30)

    @measured("authority.snapshot")
    def _snapshot(self, actor, principal):
        self._remaining()
        actor, principal = normalize_bot_principal(actor), normalize_bot_principal(principal)
        self._selection_error = None
        rows, virtual, observation = read_selection(self._connection_factory, principal)
        if not rows:
            raise TinfoDenied(404)
        rows, virtual, self._selection_error = account_selector.selected_rows(
            principal, rows, virtual
        )
        selected = next((row for row in rows if row.current), rows[0])
        if actor != principal and not selected.visible:
            raise TinfoDenied()
        return rows, _entry(rows, virtual), observation

    def native_binding(self, actor):
        self._remaining()
        return native_binding(self._connection_factory, actor)

    @measured("authority.verify")
    def verify(self, prepared):
        target = prepared.authorized_target
        _, _, observation = self._snapshot(target.actor, target.principal)
        if observation != target.binding_observation:
            raise TinfoDenied()

    @measured("authority.verify_initial")
    def verify_initial(self):
        actor, principal, observation = self._initial
        if self._snapshot(actor, principal)[2] != observation:
            raise TinfoDenied()

    def _store(self, identity, *, merged=False):
        options = {"lock_timeout": self._remaining()}
        if merged:
            options["max_file_bytes"] = MAX_BYTES
        return PublicationStore(self._root, identity, **options)

    def prepare(self, actor, principal, *, include_history=False, history_dan_id=None, history_dan_version="2025", b30_command=None, trend_command=None, summary_command=False, recommendation_command=False, held_recommendation=None, merged_denial=None):
        rows, entry, observation = self._snapshot(actor, principal)
        self._initial = (actor, principal, observation)
        if getattr(self, "_selection_error", None):
            raise MergedBindError(
                self._selection_error if actor == principal else "查不到呢，可能不给看哦~"
            )
        virtual = entry["current_slot"] == 0
        if virtual and merged_denial:
            # Check the resolved slot before reading or building a merged publication.
            raise MergedBindError(merged_denial)
        ids = tuple(entry["ids"]) if virtual else (entry["ids"][entry["current_index"]],)
        profile = entry["ids"][entry["current_index"]]
        # Captured with the same binding observation verified before delivery.
        self.progress_source = entry["sources"].get(profile)
        source = entry["sources"].get(profile) if not virtual else "wahlap"
        update = "更新hiroba" if source == "hiroba" else "taikoupdate"
        self.recommendation_missing_hint = f"您还未上传数据哦~请先发送“{update}”进行上传"
        # The two attempts cover materialize -> captured publication races.
        for attempt in range(2):
            if self._snapshot(actor, principal)[2] != observation:
                raise TinfoDenied()
            if trend_command is not None:
                from .source_registration import ensure_registered
                from .materialization import build_virtual_user_id
                for member in sorted(ids):
                    ensure_registered(self._store(member, merged=virtual), self.verify_initial)
                if virtual:
                    ensure_registered(self._store(build_virtual_user_id(principal), merged=True), self.verify_initial)
            if virtual:
                options = {"current_only": True} if b30_command is not None else {}
                materialized = materialize_merged_bind_userdata(principal, entry, userdata_dir=self._root, **options)
                identity = materialized.virtual_user_id
            else:
                identity = ids[0]
            target = AuthorizedTarget(actor, principal, identity, ids, profile, observation)
            with ExitStack() as stack:
                expected = None
                if virtual:
                    publications = {}
                    for member in sorted(ids):
                        store = self._store(member, merged=True)
                        stack.enter_context(store.shared())
                        publications[member] = store.reader().publication
                    if any(value is None for value in publications.values()):
                        raise MergedBindError("合并账户数据暂不可用，请更新真实账号后重试。")
                    # Frozen native-u0-incremental-v1 read-side verification.
                    # No new recipe, receipt, publication or storage API.
                    expected = _digest({"recipe": "native-u0-incremental-v1", "principal": principal,
                        "members": [(member, publications[member]) for member in ids],
                        "profile": profile, "rule": merge_rule_revision()})
                store = self._store(identity, merged=virtual)
                stack.enter_context(store.shared())
                view = store.reader()
                if virtual and (view.manifest is None or view.manifest.get("dependencyHash") != expected):
                    continue  # ExitStack releases all leases before preparation retries.
                failure = None
                current_digest = (view.current_only or {}).get("sha256", sha256(b"").hexdigest())
                try:
                    with phase("data.current"):
                        # A held Bot sheet projects the current scores under its own
                        # native grant. This prepared object only authorizes that read.
                        if (recommendation_command and not virtual and actor == principal
                                and view.manifest and held_recommendation and held_recommendation(identity)):
                            current = None
                        else:
                            if store.repository is None and (not recommendation_command or view.manifest is None):
                                current_digest = sha256(view.current_raw()).hexdigest()
                            current = view.decoded()
                    if summary_command:
                        from datetime import datetime
                        self.summary_utime = str(datetime.fromtimestamp(round(view.file_times("current")["ctime"])))
                except Exception as error:
                    # Preserve tinfo's deferred renderer error priority. A query
                    # returning text does not start failing because current is absent.
                    current = None
                    failure = ReadFailure(isinstance(error, FileNotFoundError), "" if isinstance(error, FileNotFoundError) else str(error))
                history = None
                if include_history:
                    from .progress_support.dojo_score import build_dojo_score_map
                    history = []
                    # Dani needs only the newest matching dojo payload. Do not
                    # retain entire song-history datasets or scan when current wins.
                    from .dojo_version import dojo_payload_version
                    current_dojo = (current or {}).get('dojo') or {}
                    needs_fallback = current is not None and history_dan_id and (dojo_payload_version(current_dojo) != history_dan_version or history_dan_id not in build_dojo_score_map(current_dojo))
                    if needs_fallback:
                        for name in sorted(view.history_names(), reverse=True):
                            self._remaining()
                            try:
                                payload = view.decoded("history/" + name)
                            except (FileNotFoundError, UnicodeError, ValueError):
                                continue  # Frozen Dani skips unreadable JSON snapshots.
                            if not isinstance(payload, dict) or 'dojo' not in payload:
                                continue
                            dojo = payload.get('dojo') or {}
                            if dojo_payload_version(dojo) == history_dan_version and history_dan_id in build_dojo_score_map(dojo):
                                history.append({'fileName': name, 'payload': {'dojo': dojo}})
                                break
                    history = tuple(history)
                if b30_command is not None:
                    from ..bxx_summary import score_digest
                    self.b30_context = score_digest([list(ids), profile]) if virtual else None
                    from .b30_history import capture
                    try:
                        history = capture(self,view,store,b30_command,current)
                    except (TinfoDenied,TinfoUnavailable):
                        raise
                    except Exception as error:
                        # Preserve B30 Application error mapping at its render branch.
                        self.b30_preparation_error = error
                        history = ()
                if trend_command is not None:
                    from .trend_history import capture
                    history = capture(self, view, store, trend_command)
                publication = view.publication
                if recommendation_command:
                    self.recommendation_publication = publication
                    self.recommendation_observed_at = (view.manifest.get('fileMtimes', {}).get('current')
                                                       if publication else None)
                    if publication and failure is None and self.recommendation_observed_at is None:
                        self.recommendation_observed_at = view.file_times('current')['mtime']
                provenance = Provenance(
                    "native-publication" if publication else "native-legacy",
                    _digest(publication) if publication else current_digest,
                    None, expected, ids, profile)
                if include_history or b30_command is not None or trend_command is not None:
                    from dataclasses import replace
                    observation_id = _digest({'current': provenance.current_view, 'history': history})
                    provenance = replace(provenance, current_view=observation_id, history_view=observation_id)
                prepared = PreparedPrivateInput(target, current, history, provenance, failure)
            self.verify(prepared)
            return prepared
        raise TinfoUnavailable()

    def annual_history(self, prepared):
        """Capture once, only on first issue, against the authorized publication."""
        from .b30_history import _history_snapshot_inputs

        self.verify(prepared)
        target = prepared.authorized_target
        store = self._store(target.user_id, merged=prepared.provenance.dependency_hash is not None)
        with store.shared():
            view = store.reader()
            if view.publication:
                digest = _digest(view.publication)
            else:
                digest = sha256(view.current_raw()).hexdigest()
            if digest != prepared.provenance.current_view:
                raise TinfoUnavailable()
            return list(_history_snapshot_inputs(view, batch=True))

    def prepare_b30(self, actor, principal, command):
        return self.prepare(actor,principal,b30_command=command)

    def prepare_trend(self, actor, principal, command):
        return self.prepare(actor, principal, trend_command=command)

    def prepare_display(self, actor, principal):
        private = self.prepare(actor, principal)
        from .display_prepare import prepare
        prepare(self, private)
        return private
