"""Synthetic Center SQL selection, owner publications and frozen recommendation delivery."""
from dataclasses import replace
import json
import os
import sqlite3
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from taiko_bot.makina.native import NativeReader, NativeReadError
from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.batch import BatchStore
from taiko_bot.portfolio.bot import PUBLIC_FILES
from taiko_bot.portfolio.inputs import revision
from taiko_bot.runtime.player.center.binding_snapshot import native_binding
from taiko_store.publication import PublicationStore


class _Connection:
    """Only the existing two Center binding SELECTs are available in this fixture."""
    def __init__(self, state):
        self.state = state

    def cursor(self):
        return self

    def execute(self, query, args):
        if not query.startswith("SELECT ") or " FOR UPDATE" in query:
            raise AssertionError("binding access must be read only")
        self.table = "state" if "taiko_bind_identity_state" in query else "bindings"
        self.actor, = args

    def fetchall(self):
        assert self.table == "bindings"
        return [r for r in self.state.records if r[1] == self.actor]

    def fetchone(self):
        assert self.table == "state"
        return self.actor, int(self.state.virtual)

    def commit(self):
        pass

    def close(self):
        pass


def action(index):
    chart = f"song:{index}:course:4"
    return dict(actionId=f"a{index}", family=f"song:{index}", module="pb", chart_id=chart,
                title=f"合成曲 {index}", course=4, stars=6, kind="stable_pb", goal="达到目标分",
                target=900000, challenge=None, lifecycle={"field": "high_score", "threshold": 900000},
                evidence={"b4": None, "details": {"private": "owner-only"}})


class NativeFixture:
    def __init__(self, root, player="10001", source="wahlap"):
        self.root, self.player, self.source = Path(root), player, source
        self.songs = self.root / "songs"
        self.userdata = self.root / "userdata"
        self.batches = self.root / "batches"
        self.actor = "onebot_v11:100000"
        self.songs.mkdir()
        catalog = [dict(id=i, song_name=f"合成曲 {i}", shelf_status=0, level_4=6) for i in range(1, 31)]
        for index, name in enumerate(PUBLIC_FILES):
            (self.songs / name).write_text(json.dumps(catalog if index < 2 else {}), encoding="utf-8")
        self.state = SimpleNamespace(virtual=False, records=[(1, self.actor, player, 1, 1, source, 0)])
        self.provider = SimpleNamespace(native_binding=lambda actor: native_binding(lambda: _Connection(self.state), actor))
        self.reader = NativeReader(self.provider, self.userdata, self.songs, self.batches, self.root / "makina")
        self.store = BatchStore(self.batches, self.player, makina_root=self.root / "makina")

    def set_offered(self, song, offered):
        path = self.songs / "song_data_raw.json"
        catalog = json.loads(path.read_text(encoding="utf-8"))
        next(row for row in catalog if row["id"] == song)["shelf_status"] = 0 if offered else 1
        path.write_text(json.dumps(catalog), encoding="utf-8")

    def publish(self, current):
        source = PublicationStore(self.userdata, self.player)
        with source.exclusive():
            self.publication = source.commit({"current": json.dumps(current).encode("utf-8")})
            self.current = source.reader().decoded()
        return self.publication

    def offer(self, pool):
        batch = self.store.query(self.publication["commitId"], digest(self.current), self.current,
            lambda: dict(catalogRevision=revision(self.songs), coreVersion="qa", cohortRevision="qa",
                         modelVersions={}, scoringAssumption="", candidatePool=pool),
            sequence=self.publication["sequence"])
        return batch


class NativeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=os.environ.get("QA_RUN_TMPDIR"))
        self.addCleanup(self.temp.cleanup)
        self.fx = NativeFixture(self.temp.name)
        self.current = dict(_meta=dict(source="wahlap", source_account=self.fx.player, merge_topology=[]),
                            songs=[])
        self.fx.publish(self.current)

    def test_binding_errors_are_closed_and_input_cannot_address_an_account(self):
        def never_connect():
            self.fail("unvalidated caller reached Center")

        with self.assertRaises(NativeReadError) as error:
            native_binding(never_connect, self.fx.player)
        self.assertEqual(error.exception.code, "unavailable")
        self.fx.state.records = [("malformed",)]
        with self.assertRaises(NativeReadError):
            self.fx.provider.native_binding(self.fx.actor)

        def unavailable():
            raise ConnectionError("synthetic private driver details")

        with self.assertRaises(NativeReadError) as error:
            native_binding(unavailable, self.fx.actor)
        self.assertNotIn("private", str(error.exception))

    def test_first_use_automatically_invokes_the_existing_recommendation_owner(self):
        fx = self.fx
        inputs = fx.batches / 'inputs'
        inputs.mkdir(parents=True)
        (inputs / 'catalog.json').write_text('{}')
        def calculate(*args, **kwargs):
            kwargs['verify']()
            return fx.offer([action(i) for i in range(1, 6)])
        with patch('taiko_bot.portfolio.service.query', side_effect=calculate) as query, fx.reader.grant(fx.actor) as g:
            self.assertTrue(g.actions())
            self.assertTrue(g.actions())
            query.assert_called_once()

    def test_unavailable_new_recommendations_do_not_revoke_a_valid_native_lease(self):
        fx = self.fx
        inputs = fx.batches / 'inputs'
        inputs.mkdir(parents=True)
        (inputs / 'catalog.json').write_text('{}')
        with patch('taiko_bot.portfolio.service.query', side_effect=ValueError('unavailable material')):
            with self.assertLogs('taiko_bot.makina.recommendations', level='WARNING'), fx.reader.grant(fx.actor) as g:
                self.assertEqual(g.actions(), ())
                g.verify()

    def test_selected_owner_only_and_u0_fails_before_publication_io(self):
        fx = self.fx
        fx.state.records += [(2, fx.actor, "10002", 2, 0, "wahlap", 0)]
        fx.state.virtual = True
        reader = NativeReader(fx.provider, fx.root / "does-not-exist", fx.songs, fx.batches)
        with self.assertRaises(NativeReadError) as error, reader.grant(fx.actor):
            self.fail("u0 acquired a grant")
        self.assertEqual(error.exception.code, "merged")
        self.assertFalse((fx.root / "does-not-exist").exists())
        fx.state.virtual = False
        with self.assertRaises(NativeReadError) as error, reader.grant("onebot_v11:100001"):
            self.fail("unbound account acquired a grant")
        self.assertEqual(error.exception.code, "unbound")
        with self.assertRaises(NativeReadError) as error, fx.reader.grant(fx.actor) as g:
            self.assertEqual(g.player_id, "10001")
            fx.state.records = [fx.state.records[1]]
            g.verify()
        self.assertEqual(error.exception.code, "changed")

    def test_lease_freezes_source_and_catalog(self):
        fx = self.fx
        pub = fx.publication
        with fx.reader.grant(fx.actor) as grant:
            self.assertEqual((grant.publication_id, grant.sequence, grant.previous_publication_id),
                (pub["commitId"], pub["sequence"], pub["previousCommitId"]))
            self.assertEqual(grant.lineage, ("wahlap", fx.player, ()))
            self.assertEqual(grant.fingerprint, digest(fx.current))
            self.assertEqual(grant.actions(), ())
            with self.assertRaises(PermissionError):
                fx.store.makina_display(replace(grant, fingerprint="forged"))
            self.assertFalse(fx.batches.exists())
        with self.assertRaises(PermissionError):
            grant.verify()
        with self.assertRaises(NativeReadError) as error, fx.reader.grant(fx.actor) as grant:
            (fx.songs / PUBLIC_FILES[-1]).write_text("different", encoding="utf-8")
            grant.verify()
        self.assertEqual(error.exception.code, "changed")

    def test_publication_conflict_and_merged_payload(self):
        fx = self.fx
        with self.assertRaises(NativeReadError), fx.reader.grant(fx.actor) as g:
            # Simulate an out-of-protocol writer that contradicts its receipt.
            manifest = fx.userdata / ".taiko-publications" / fx.player / "committed.json"
            changed = dict(fx.publication, sequence=fx.publication["sequence"] + 1)
            manifest.write_text(json.dumps(changed))
            g.verify()
        manifest.write_text(json.dumps(fx.publication))
        self.current["_meta"]["merge_topology"] = ["10002"]
        fx.publish(self.current)
        with self.assertRaises(NativeReadError) as error, fx.reader.grant(fx.actor):
            self.fail("merged native payload accepted")
        self.assertEqual(error.exception.code, "merged")

    def test_projection_receipt_and_legacy_owner_backfill(self):
        fx = self.fx
        pool = [action(i) for i in range(1, 10)]
        batch = fx.offer(pool)
        displayed = [a["actionId"] for a in batch["displayActions"]]
        self.assertGreater(len(pool), len(displayed))
        with fx.reader.grant(fx.actor) as g:
            cards = g.actions()
            self.assertEqual([a["actionId"] for a in cards], displayed)
            for card in cards:
                self.assertNotIn("evidence", card)
                self.assertEqual(card["batchId"], batch["batchId"])
                self.assertEqual(card["fingerprint"], g.fingerprint)
            self.assertEqual(fx.store.events(), [])
            hidden = next(a["actionId"] for a in pool if a["actionId"] not in displayed)
            with self.assertRaises(PermissionError):
                g.deliver(batch["batchId"], [hidden])
            g.deliver(batch["batchId"], displayed[:1])
            g.deliver(batch["batchId"], displayed[:1])
            self.assertEqual(g.action_status(cards[0]), "available")
            with self.assertRaises(PermissionError):
                fx.store.makina_display(object())
        self.assertEqual([e["actionId"] for e in fx.store.events()], displayed[:1])
        receipts = list((fx.root / "makina/recommendation-displays").glob("*/*.json"))
        self.assertEqual(len(receipts), len(displayed))
        for path in receipts:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            path.unlink()
        with fx.reader.grant(fx.actor) as g:
            self.assertEqual([row['actionId'] for row in g.actions()], displayed)
        self.assertTrue(all(path.exists() for path in receipts))
        with fx.store._transaction(read=True) as db:
            state = json.loads(db.execute("SELECT state FROM batches").fetchone()[0])
            self.assertNotIn("makinaDisplay", state)
            self.assertNotIn("displayCatalogRevision", state)
        fx.offer(pool)
        with fx.reader.grant(fx.actor) as g:
            self.assertEqual([a["actionId"] for a in g.actions()], displayed)
        fx.publish(dict(self.current, extra=1))
        with fx.reader.grant(fx.actor) as g:
            self.assertEqual(g.actions(), ())

    def test_opt_in_and_cache_failure_never_change_owner_rows(self):
        fx = self.fx
        pool = [action(i) for i in range(1, 10)]
        fx.store.makina_root = None
        first = fx.offer(pool)
        def owner_image():
            with fx.store._transaction(read=True) as db:
                return tuple(db.execute("SELECT id, snapshot, fingerprint, sequence, material, baseline, state "
                                        "FROM batches").fetchone())
        before = owner_image()
        self.assertFalse((fx.root / "makina").exists())
        with fx.reader.grant(fx.actor) as g:
            self.assertEqual([row['actionId'] for row in g.actions()], [row['actionId'] for row in first['displayActions']])
        self.assertEqual(before, owner_image())
        target = fx.root / "private"
        target.mkdir(mode=0o700)
        alias = fx.root / "alias"
        alias.symlink_to(target, target_is_directory=True)
        for root in ("relative-cache", alias):
            fx.store.makina_root = root
            with self.assertLogs("taiko_bot.portfolio.makina_display", level="WARNING"):
                self.assertEqual(fx.offer(pool)["displayActions"], first["displayActions"])
            self.assertFalse(any(target.iterdir()))
            self.assertEqual(owner_image(), before)
        fx.store.makina_root = fx.root / "makina"
        fx.offer(pool)
        self.assertEqual((fx.root / "makina").stat().st_mode & 0o777, 0o700)
        self.assertEqual(owner_image(), before)
        with fx.reader.grant(fx.actor) as g:
            self.assertTrue(g.actions())

    def test_projection_requires_valid_frozen_actions_but_not_score_baseline(self):
        fx = self.fx
        pool = [action(i) for i in range(1, 10)]
        batch = fx.offer(pool)
        # A previously cached sidecar cannot vouch for a corrupted owner pool.
        with fx.store._transaction() as db:
            db.execute("UPDATE batches SET material=json_set(material,'$.candidatePool','not an action array'),"
                       "baseline='not JSON'")
        with fx.reader.grant(fx.actor) as g:
            with self.assertRaises((ValueError, sqlite3.Error)):
                g.actions()
        with fx.store._transaction() as db:
            db.execute("UPDATE batches SET state=json_remove(state,'$.displayIds')")
        with fx.reader.grant(fx.actor) as g:
            self.assertEqual(g.actions(), ())

    def test_display_rejects_stale_catalog_and_distinguishes_rotation_from_revocation(self):
        fx = self.fx
        pool = [action(i) for i in range(1, 10)]
        fx.offer(pool)
        with fx.reader.grant(fx.actor) as g:
            old = g.actions()[0]
            args = (g.publication_id, g.fingerprint, fx.current, None)
            fx.store.query(*args, operation="rotate", sequence=g.sequence, eligible=g.eligible)
            self.assertEqual(g.action_status(old), "available")
            fx.store.query(*args, operation="query", sequence=g.sequence, eligible=g.eligible - {old["chartId"]})
            self.assertEqual(g.action_status(old), "revoked")
            # The transport may confirm an action that rotated away in flight.
            g.deliver(old["batchId"], [old["actionId"]])
        delivered = [e for e in fx.store.events() if e["eventType"] == "RecommendationDelivered"]
        self.assertEqual([e["actionId"] for e in delivered], [old["actionId"]])
        fx.set_offered(12, False)
        with fx.reader.grant(fx.actor) as g:
            # The original recommendation catalog remains frozen. The native
            # lease independently verifies today's catalog and current shelf.
            cards = g.actions()
            self.assertTrue(cards)
            self.assertNotEqual(cards[0]['catalogRevision'], g.catalog_revision)
            self.assertEqual(g.action_status(cards[0]), 'available')
            forged = dict(cards[0], catalogRevision=g.catalog_revision)
            self.assertEqual(g.action_status(forged), 'missing')
        fx.set_offered(int(cards[0]['chartId'].split(':')[1]), False)
        with fx.reader.grant(fx.actor) as g:
            self.assertNotIn(cards[0]['chartId'], {card['chartId'] for card in g.actions()})

    def test_series_replays_only_verified_adjacent_source_objects(self):
        fx = self.fx
        anchor = fx.publication
        ids = []
        for n in (1, 2, 3):
            current = dict(self.current, songs=[dict(song_no=4, level=4, stage_cnt=n)])
            ids.append(fx.publish(current)["commitId"])
        chart = "song:4:course:4"
        with fx.reader.grant(fx.actor) as g:
            def read_series():
                return g.evidence_series(anchor["sequence"], anchor["commitId"], [chart])
            series = read_series()
            self.assertEqual([point[chart]["publication"] for point in series], ids)
            self.assertEqual([point[chart]["parent"] for point in series], [anchor["commitId"]] + ids[:-1])
            self.assertEqual([point[chart]["record"]["stage_cnt"] for point in series], [1, 2, 3])
            self.assertNotIn("songs", series[0][chart])
            series[0][chart]["record"]["stage_cnt"] = 99
            self.assertEqual(read_series()[0][chart]["record"]["stage_cnt"], 1)
            self.assertIsNone(g.evidence_series(anchor["sequence"], "0" * 32, [chart]))
            self.assertIsNone(g.evidence_series(anchor["sequence"] - 40, anchor["commitId"], [chart]))
        path = fx.userdata / ".taiko-publications" / fx.player / "commits" / (ids[1] + ".json")
        path.unlink()
        with fx.reader.grant(fx.actor) as g:
            self.assertIsNone(g.evidence_series(anchor["sequence"], anchor["commitId"], [chart]))
            # A later adjacent child can still prove its parent after a gap.
            self.assertEqual(g.evidence_series(g.sequence - 1, ids[1], [chart])[0][chart]["publication"], ids[2])

    def test_evidence_series_rejects_mixed_lineage_and_tampered_parent(self):
        fx = self.fx
        anchor = fx.publication
        wrong = dict(self.current, _meta=dict(source="wahlap", source_account="10009"))
        intermediate = fx.publish(wrong)
        fx.publish(self.current)
        with fx.reader.grant(fx.actor) as g:
            self.assertIsNone(g.evidence_series(anchor["sequence"], anchor["commitId"], ["song:1:course:4"]))
        parent = fx.userdata / ".taiko-publications" / fx.player / "commits" / (intermediate["commitId"] + ".json")
        parent.write_text(json.dumps(dict(intermediate, sequence=99)))
        with fx.reader.grant(fx.actor) as g:
            self.assertIsNone(g.evidence_series(anchor["sequence"], anchor["commitId"], ["song:1:course:4"]))

    def test_raw_legacy_duplicates_are_ambiguous_after_decoding(self):
        fx = self.fx
        catalog = json.loads((fx.songs / PUBLIC_FILES[0]).read_text())
        catalog[0]["legacy_ids"] = [101]
        (fx.songs / PUBLIC_FILES[0]).write_text(json.dumps(catalog))
        self.current["songs"] = [dict(song_no=k, level=4, stage_cnt=1) for k in (1, 101)]
        fx.publish(self.current)
        with fx.reader.grant(fx.actor) as g:
            self.assertEqual(len(g.current["songs"]), 1)
            self.assertEqual(g.ambiguous_charts, {"song:1:course:4"})
            self.assertNotIn("song:1:course:4", g.raw_chart_ids)
        self.current["songs"] = [dict(song_no=101, level=4, stage_cnt=1)]
        fx.publish(self.current)
        with fx.reader.grant(fx.actor) as g:
            self.assertEqual(g.raw_chart_ids["song:1:course:4"], "song:101:course:4")
