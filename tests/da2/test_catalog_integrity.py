"""A damaged catalog must fail before any chart can be rendered."""
import unittest
from pathlib import Path
from unittest.mock import call, patch

from da2.catalog import _decode


class CatalogIntegrityTest(unittest.TestCase):
    def test_reject_partial_or_unplayable_songs(self):
        song = {"id": 1, "shelf_status": 0, **{f"level_{i}": i for i in range(1, 6)}}
        for rows in ([], [(2, 0, None, song)], [(1, 1, None, song)],
                     [(2, 0, None, song), (2, 1, None, song)],
                     [(1, 0, None, {"id": 1, "shelf_status": 0})],
                     [(1, 0, None, dict(song, shelf_status=None))], [(1, 0, None, dict(song, shelf_status=1))]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                _decode("song_data.json", rows)
        self.assertEqual(_decode("song_data.json", [(1, 0, None, song)]), [song])

    def test_reject_empty_supporting_data(self):
        for name, payload in (("region_map.json", {}), ("grade_dojo_nijiiro_2026_simple.json", {"grades": []}),
                              ("rating_structured_with_ids.json", {}), ("constants_id_v2.csv", ["id"])):
            with self.subTest(name=name), self.assertRaises(ValueError):
                _decode(name, [(1, 0, None, payload)])

    def test_absent_files_still_request_both_datasets(self):
        from taiko_bot.offline import chart_availability as availability

        root = Path("/nonexistent/catalog")
        with patch.object(availability, "read_json", side_effect=[[{"id": 1}], ValueError("missing raw")]) as read:
            with self.assertRaisesRegex(ValueError, "missing raw"):
                availability.load_cn_available_chart_keys(root / "song_data.json")
        self.assertEqual(read.call_args_list, [call(root / name) for name in ("song_data.json", "song_data_raw.json")])

    def test_nonempty_scores_cannot_produce_an_unmatched_card(self):
        from taiko_bot.runtime.player.center.display_support.draw_dress import _playable_records

        for row in ({"song_no": 3, "level": 4}, {"song_no": 1, "level": 9}):
            with self.assertRaisesRegex(ValueError, "no matching"):
                _playable_records([row], {1: {"shelf_status": 0}})

    def test_recommendation_stars_follow_the_catalog(self):
        from taiko_bot.runtime.player.center.recommendation_support import recommend_image as image

        rows = [{"id": 42, "level_4": 9, "level_5": 10}]
        with patch.object(image, "load_public_json", side_effect=[rows, []]):
            self.assertEqual(image._load_song_star_map(), {(42, 4): "9", (42, 5): "10"})
            with self.assertRaises(ValueError):
                image._load_song_star_map()

    def test_ranking_does_not_mutate_published_rows(self):
        from taiko_bot.runtime.player.center import twso

        rows = [{"taiko_no": n} for n in ("12", "1234567890", "24")]
        with patch.object(twso, "load_public_json", return_value=rows):
            self.assertEqual(twso.find_player("24")["cn_rank"], 2)
            self.assertNotIn("cn_rank", rows[-1])
            self.assertIsNone(twso.find_player("25"))
