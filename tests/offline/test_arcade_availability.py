import copy
import json
from pathlib import Path
import tempfile
import unittest

from taiko_bot.offline.arcade_availability import audit_catalog
from taiko_bot.offline.arcade_availability_audit import main
from taiko_bot.offline.arcade_availability_sources import parse_official_list


def song(sid=7, title="曲名", shelf=1, **extra):
    return {"id": sid, "nijiiro_id": sid, "song_name_jp": title, "shelf_status": shelf,
            **{f"level_{i}": value for i, value in enumerate([1, 2, 3, 4, "-"], 1)}, **extra}


def wiki(no="7", title="曲名", deleted=0, **extra):
    return {"songNo": no, "title": title, "version": ["NAC"], "isDeleted": deleted, **extra}


def official(title="曲名", **extra):
    return {"title": title, "levels": ["1", "2", "3", "4", "-"], "conditions": [],
            "source": "https://taiko.namco-ch.net/taiko/en/songlist/pops.php", **extra}


def classify(songs=None, database=None, listing=None):
    return audit_catalog(songs or [song()], database or [], {"songs": listing or []})["records"][0]


class AvailabilityTests(unittest.TestCase):
    def test_mainland_and_overseas_are_independent(self):
        self.assertEqual(classify(database=[wiki()])["classification"], "overseas_only")
        self.assertEqual(classify([song(shelf=0)])["classification"], "cn_available")
        self.assertEqual(classify(database=[wiki(deleted=1)])["classification"], "removed_candidate")
        self.assertEqual(classify()["classification"], "pending")
        self.assertEqual(classify([song(shelf=0)], [wiki(deleted=1)])["classification"], "cn_available")
        self.assertIn("cn_available_but_wiki_removed", classify([song(shelf=0)], [wiki(deleted=1)])["issues"])

    def test_missing_and_invalid_flags_are_not_available(self):
        for value in (None, "", 2, False, [], {}):
            with self.subTest(value=value):
                self.assertEqual(classify(database=[wiki(deleted=value)])["arcade_status"], "unknown")

    def test_region_restrictions_do_not_mean_global_removal(self):
        self.assertEqual(classify(database=[wiki(isAsiaBanned=1, isKrBanned=1)])["arcade_status"], "available")

    def test_identity_and_platform_conflicts_fail_closed(self):
        for entry in (wiki(title="同编号别曲"), wiki(title="【双打】曲名"), wiki(version=["NS2"])):
            self.assertEqual(classify(database=[entry], listing=[official()])["arcade_status"], "unknown")
        self.assertEqual(classify(database=[wiki(), wiki(deleted=1)])["arcade_status"], "unknown")

    def test_translated_title_cannot_hide_double_play_identity(self):
        songs = [song(title="【双打】曲名", song_name="曲名")]
        self.assertEqual(classify(songs, [wiki()], [official()])["arcade_status"], "unknown")

    def test_typographical_quotes_and_hyphens_preserve_identity(self):
        result = classify([song(title="DREAMERS' PARADISE")], [wiki(title="DREAMERS’ PARADISE")])
        self.assertEqual(result["classification"], "overseas_only")
        result = classify([song(title="Paradisus-Paradoxum")], [wiki(title="Paradisus‐Paradoxum", deleted=1)])
        self.assertEqual(result["classification"], "removed_candidate")

    def test_explicit_nonnumeric_mapping_and_conflicting_flags(self):
        songs = [song(wiki_song_nos=["AC_7"])]
        self.assertEqual(classify(songs, [wiki(no="AC_7", deleted=1)])["classification"], "removed_candidate")
        result = classify(songs, [wiki(), wiki(no="AC_7", deleted=1)], [official()])
        self.assertEqual(result["arcade_status"], "unknown")
        self.assertIn("wiki_removal_conflict", result["issues"])

    def test_title_only_wiki_match_never_becomes_identity(self):
        result = classify(database=[wiki(no="AC_7", deleted=1)])
        self.assertEqual(result["arcade_status"], "unknown")
        self.assertEqual(result["wiki_title_candidates"][0]["song_no"], "AC_7")

    def test_official_listing_requires_matching_difficulties_and_unique_title(self):
        self.assertEqual(classify(listing=[official()])["classification"], "overseas_only")
        self.assertEqual(classify(listing=[official(levels=["1", "2", "3", "5", "-"])])["arcade_status"], "unknown")
        self.assertEqual(classify([song(), song(sid=8)], listing=[official()])["arcade_status"], "unknown")

    def test_expired_campaign_and_secret_are_not_current_availability(self):
        for condition in ("CAMPAIGN", "SECRET", "CODE"):
            self.assertEqual(classify(listing=[official(conditions=[condition])])["arcade_status"], "unknown")

    def test_official_listing_conflicts_with_wiki_removal(self):
        result = classify(database=[wiki(deleted=1)], listing=[official()])
        self.assertEqual(result["arcade_status"], "unknown")
        self.assertEqual(result["evidence_grade"], "conflicting")

    def test_absence_or_fetch_failure_is_not_removal(self):
        report = audit_catalog([song()], [], {"songs": [], "failures": [{"error": "Timeout"}]})
        self.assertEqual(report["records"][0]["arcade_status"], "unknown")
        self.assertEqual(report["summary"]["official_fetch_failures"], 1)

    def test_repeatability_no_mutation_and_historical_scope(self):
        inputs = ([song(), song(sid=100001, shelf=2, legacy_ids=[12])], [wiki(deleted=1)])
        frozen = copy.deepcopy(inputs)
        first = audit_catalog(*inputs)
        self.assertEqual(first, audit_catalog(*inputs))
        self.assertEqual(inputs, frozen)
        self.assertEqual(first["summary"]["historical_identity_records"], 1)

    def test_official_parser_preserves_title_and_conditions(self):
        html = '<table><tr><th>【双打】 曲名<span class="new">NEW!</span><span class="icoCampaign">CAMPAIGN</span><p>副标题</p></th><td></td><td>1</td><td>2</td><td>3</td><td>4</td><td>-</td></tr></table>'
        row = parse_official_list(html.encode(), "https://example.org")[0]
        self.assertEqual(row["title"], "【双打】 曲名")
        self.assertEqual(row["conditions"], ["CAMPAIGN"])
        with self.assertRaises(ValueError):
            parse_official_list(b'<html>Maintenance</html>', "https://example.org")

    def test_cli_outputs_only_new_directory_and_preserves_input_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inputs = root / "inputs"
            inputs.mkdir()
            catalog, database = inputs / "catalog.json", inputs / "wiki.json"
            catalog.write_text(json.dumps([song()]))
            database.write_text(json.dumps([wiki()]))
            original = catalog.read_bytes(), database.read_bytes()
            argv = ["--catalog", str(catalog), "--wiki", str(database), "--output", str(root / "report")]
            main(argv)
            self.assertEqual(original, (catalog.read_bytes(), database.read_bytes()))
            self.assertTrue((root / "report/cn-absent.csv").is_file())
            with self.assertRaises(FileExistsError):
                main(argv)
            with self.assertRaises(SystemExit):
                main(argv[:-1] + [str(inputs / "unsafe")])


if __name__ == "__main__":
    unittest.main()
