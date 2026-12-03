import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from taiko_bot.offline.arcade_removal_audit import attach_observations, main
from taiko_bot.offline.arcade_removal_evidence import (
    evidence_key, join_removal_evidence, parse_official_notices, parse_wiki_removals,
)


SOURCE = "https://example.org/removals"
TABLE = "|''26/11/20''|''Song''|120|[[★×1>x]]|[[★×2>x]]|[[★×3>x]]|[[★×4>x]]|-|100日|"
MARKER = "より、以下の楽曲がサヨナラ曲となり、期日以降のプレイが出来なくなります。"


def post(text):
    return {"url": SOURCE, "published": "2026-10-14", "text": text}


def song(sid=1, title="Song", levels=(1, 2, 3, 4, "-")):
    return {"id": sid, "shelf_status": 1, "song_name_jp": title,
            **{f"level_{i}": v for i, v in enumerate(levels, 1)}}


def audit(songs):
    return {"records": [{"id": s["id"], "title": s["song_name_jp"], "classification": "pending", "cn_status": "absent"} for s in songs]}


class RemovalEvidenceTests(unittest.TestCase):
    def test_table_inheritance_reset_and_entities(self):
        table = TABLE + "\n" + TABLE.replace("''26/11/20''", "~").replace("''Song''", " ''A&#9829;'' ")
        table += "\n|>|>|header|\n" + TABLE.replace("''26/11/20''", "~")
        events, rejected = parse_wiki_removals(table, SOURCE)
        self.assertEqual([e["title"] for e in events], ["Song", "A♥"])
        self.assertEqual(events[1]["source_line"], 2)
        self.assertEqual(len(rejected), 1)

    def test_future_table_and_missing_difficulty(self):
        events, _ = parse_wiki_removals(TABLE.replace("''26/11/20''", "''26/12/16''&br;COLOR(red){''(予定)''}"), SOURCE)
        self.assertEqual(events[0]["effective_at"], "2026-12-16T07:00:00+09:00")
        events, rejected = parse_wiki_removals(TABLE.replace("[[★×1>x]]", "?"), SOURCE)
        self.assertFalse(events)
        self.assertTrue(rejected)

    def test_notice_uses_play_deadline_and_preserves_double_play(self):
        text = "２０２６年１１月２０日（金）７：００\n" + MARKER + "\n・Song\n・【双打】 Song\n・Next\n▼上記楽曲について\n2026年11月2日(月)0:00"
        events, rejected = parse_official_notices([post(text)])
        self.assertFalse(rejected)
        self.assertEqual([e["title"] for e in events], ["Song", "【双打】 Song", "Next"])
        self.assertEqual({e["effective_at"] for e in events}, {"2026-11-20T07:00:00+09:00"})

    def test_explicit_includes_double_play_and_typographic_quotes(self):
        events, _ = parse_official_notices([post("2026年11月20日(金)7:00" + MARKER + "\n・Song （【双打】を含む）")])
        self.assertEqual([e["title"] for e in events], ["Song", "【双打】 Song"])
        self.assertEqual(evidence_key('Over “Quartzer”'), evidence_key('Over "Quartzer"'))
        self.assertNotEqual(evidence_key("Song"), evidence_key("〖双打〗 Song"))

    def test_version_scoped_and_undated_notices_rejected(self):
        for text in [MARKER + "\n・Song", "2026年11月20日(金)7:00" + MARKER + "\n■旧Ver.以前の筐体\n・Song"]:
            events, rejected = parse_official_notices([post(text)])
            self.assertFalse(events)
            self.assertTrue(rejected)

    def test_wrapped_title_does_not_match_an_unrelated_shorter_song(self):
        events, rejected = parse_official_notices([post("2026年11月20日(金)7:00" + MARKER + "\n・Song\nContinuation\n・Next")])
        self.assertEqual([e["title"] for e in events], ["Next"])
        self.assertEqual(rejected[0]["reason"], "wrapped_song_title_requires_review")

    def test_date_boundary_and_inputs_unchanged(self):
        songs = [song()]
        table, _ = parse_wiki_removals(TABLE, SOURCE)
        notices, _ = parse_official_notices([post("2026年11月20日(金)7:00" + MARKER + "\n・Song")])
        original = copy.deepcopy((songs, table, notices))
        for at, timing in [("2026-11-20T05:59:59+08:00", "scheduled"), ("2026-11-20T06:00:00+08:00", "effective")]:
            report = join_removal_evidence(songs, audit(songs), table, notices, as_of=at)
            row = report["records"][0]
            self.assertEqual(row["events"][0]["timing"], timing)
            self.assertEqual(row["result"], "dated_primary")
            self.assertEqual(row["cn_catalog_status"], "absent")
        self.assertEqual((songs, table, notices), original)
        with self.assertRaises(ValueError):
            join_removal_evidence(songs, audit(songs), table, notices, as_of="2026-11-20")

    def test_duplicate_title_requires_unique_difficulty_and_date_agreement(self):
        table, _ = parse_wiki_removals(TABLE, SOURCE)
        notices, _ = parse_official_notices([post("2026年12月20日(日)7:00" + MARKER + "\n・Song")])
        songs = [song(), song(2)]
        report = join_removal_evidence(songs, audit(songs), table, notices, as_of="2026-12-03T00:00:00+08:00")
        self.assertTrue(all(r["result"] == "no_dated_match" for r in report["records"]))
        songs[1]["level_4"] = 8
        report = join_removal_evidence(songs, audit(songs), table * 2, notices, as_of="2026-12-03T00:00:00+08:00")
        self.assertEqual(report["records"][0]["result"], "dated_secondary")
        self.assertEqual(len(report["records"][0]["events"]), 1)
        self.assertIn("removal_table_difficulty_mismatch", report["records"][1]["issues"])

    def test_observations_cannot_silently_change_identity_or_status(self):
        rows = {"records": [{"id": 1, "title": "Song", "result": "dated_primary", "events": []}]}
        note = {"id": 1, "title": "Song", "kind": "rerelease_lead", "statement": "Review later release", "sources": [SOURCE], "limitations": "Identity unverified"}
        attach_observations(rows, [note])
        self.assertEqual(rows["records"][0]["result"], "dated_primary")
        for invalid in [{**note, "title": "Another"}, {**note, "sources": []}, {**note, "sources": ["file:///private"]}]:
            with self.assertRaises(ValueError):
                attach_observations(rows, [invalid])
        with self.assertRaises(ValueError):
            attach_observations(rows, [note, note])

    def test_past_removal_with_available_flag_requires_relisting_review(self):
        songs = [song()]
        data = audit(songs)
        data['records'][0]['classification'] = 'overseas_only'
        table, _ = parse_wiki_removals(TABLE, SOURCE)
        report = join_removal_evidence(songs, data, table, [], as_of='2026-12-03T00:00:00+08:00')
        row = report['records'][0]
        self.assertIn('historical_removal_needs_relisting_review', row['issues'])
        self.assertEqual(row['original_classification'], 'overseas_only')

    def test_cli_hashes_preserves_inputs_and_refuses_reuse_or_stale_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inputs = root / "inputs"
            inputs.mkdir()
            catalog = inputs / "catalog.json"
            catalog.write_text(json.dumps([song()]))
            data = audit([song()])
            data["inputs"] = {"catalog": {"sha256": hashlib.sha256(catalog.read_bytes()).hexdigest()}}
            for name, value in [("audit", data), ("observations", []), ("notices", {"items": []})]:
                (inputs / (name + ".json")).write_text(json.dumps(value))
            (inputs / "wiki.txt").write_text(TABLE)
            before = {p: p.read_bytes() for p in inputs.iterdir()}
            args = ["--catalog", str(catalog), "--audit", str(inputs / "audit.json"), "--observations", str(inputs / "observations.json"), "--notices", str(inputs / "notices.json"), "--wiki-text", str(inputs / "wiki.txt"), "--wiki-source", SOURCE, "--as-of", "2026-12-03T00:00:00+08:00", "--output", str(root / "out")]
            main(args)
            self.assertEqual({p: p.read_bytes() for p in inputs.iterdir()}, before)
            self.assertTrue((root / "out/review.csv").exists())
            with self.assertRaises(FileExistsError):
                main(args)
            catalog.write_text("[]")
            with self.assertRaisesRegex(ValueError, "Catalog differs"):
                main(args[:-1] + [str(root / "other")])


if __name__ == "__main__":
    unittest.main()
