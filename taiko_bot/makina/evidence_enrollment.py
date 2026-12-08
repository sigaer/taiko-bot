"""Enroll pre-upgrade persistent targets without changing goals or score publications."""
from collections import defaultdict
import json
from pathlib import Path
from types import SimpleNamespace

from taiko_store.publication import PublicationStore, PublicationError
from taiko_store.practice_evidence import enroll
from .durable_history import physical_scope
from .ledger import Ledger


def existing(db_path, userdata, songs, *, apply=False):
    players = defaultdict(list)
    with Ledger(db_path).snapshot() as conn:
        if conn is None:
            return dict(players=0, charts=0, skipped=0, applied=apply)
        for row in conn.execute("SELECT player,spec,baseline FROM practice_target WHERE status IN "
                                "('offered','accepted','completed') AND baseline IS NOT NULL"):
            players[row['player']].append((json.loads(row['spec']), json.loads(row['baseline'])))
    result = dict(players=0, charts=0, skipped=0, applied=apply)
    for player, targets in players.items():
        try:
            store = PublicationStore(userdata, player, read_only=True, lock_timeout=2)
            with store.shared():
                view = store.reader()
                if 'dependencyHash' in view.manifest:
                    result['skipped'] += 1
                    continue
                meta = json.loads(view.current_raw()).get('_meta') or {}
                accounts = {str(meta[k]) for k in ('source_account','sourceAccount') if meta.get(k)}
                source = meta.get('source')
                if (source not in ('wahlap','hiroba') or accounts != {player}
                        or any(meta.get(k, []) != [] for k in ('merge_topology','mergeTopology','member_ids'))):
                    result['skipped'] += 1
                    continue
                matching = [(spec, baseline) for spec, baseline in targets
                            if baseline.get('authority') == source and baseline.get('sourceAccount') == player]
                charts = {spec['chart'] for spec, _ in matching}
                raw = {spec['chart']: base.get('rawChart') for spec, base in matching}
                scope = physical_scope(SimpleNamespace(_songs=Path(songs), raw_chart_ids=raw), charts)
                if apply:
                    enroll(store, scope, view.publication['sequence'])
                result['players'] += bool(charts)
                result['charts'] += len(scope)
        except (OSError, ValueError, PublicationError):
            result['skipped'] += 1
    return result
