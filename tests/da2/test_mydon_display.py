"""Exercise the Bot's actual MyDon display, including the numbers sent to Pillow."""
import unittest
from unittest.mock import patch


class MyDonDisplayTest(unittest.TestCase):
    def test_pg_catalog_and_rendered_counts(self):
        from taiko_bot.runtime.player.center.display_support import draw_dress as card

        user = {"songs": [
            {"song_no": 1, "level": 4, "clear_cnt": 1},
            {"song_no": 1, "level": 4, "full_combo_cnt": 1, "clear_cnt": 1, "best_score_rank": 7},
            {"song_no": 1, "level": 5, "dondaful_combo_cnt": 1, "full_combo_cnt": 1,
             "best_score_rank": 8, "stage_cnt": 12},
            {"song_no": 2, "level": 4, "clear_cnt": 1, "stage_cnt": 3},
            {"song_no": 3, "level": 4, "clear_cnt": 1},
        ]}
        catalog = {1: {"shelf_status": 0}, 2: {"shelf_status": 1}}
        with patch.object(card, "song_index", return_value=catalog) as lookup, \
             patch.object(card, "_draw_text_center", wraps=card._draw_text_center) as draw, \
             patch.object(card, "_pick_highest_rating_song_name", return_value="Test"):
            card.render_my_don_image(1, userdata=user)
            lookup.assert_called_once_with(card.SONG_DATA_PATH)
            cells = [int(call.args[2]) for call in draw.call_args_list if str(call.args[2]).isdigit()]
            self.assertEqual(cells[-24:], [
                0, 0, 0, 0, 0,  # clear
                0, 0, 0, 1, 0,  # full combo
                0, 0, 0, 0, 1,  # all perfect
                1, 1, 0, 0, 0, 0, 0, 0,  # highest two levels combined
                15,  # lifetime plays include delisted songs
            ])

    def test_only_delisted_scores_still_show_lifetime_plays(self):
        from taiko_bot.runtime.player.center.display_support import draw_dress as card

        user = {"songs": [{"song_no": 1541, "level": 4, "clear_cnt": 2, "stage_cnt": 7}]}
        with patch.object(card, "song_index", return_value={1541: {"shelf_status": 1}}), \
             patch.object(card, "_draw_text_center", wraps=card._draw_text_center) as draw, \
             patch.object(card, "_pick_highest_rating_song_name", return_value=""):
            card.render_my_don_image(1, userdata=user)
        cells = [int(c.args[2]) for c in draw.call_args_list if str(c.args[2]).isdigit()]
        self.assertEqual(cells[-24:], [0] * 23 + [7])

    def test_missing_catalog_cannot_produce_a_zero_card(self):
        from taiko_bot.runtime.player.center.display_support import draw_dress as card

        with self.assertRaisesRegex(ValueError, "catalog unavailable"):
            card._playable_records([{"song_no": 1, "level": 4}], {})
        self.assertEqual(card._playable_records([], {1: {"shelf_status": 0}}), [])


if __name__ == "__main__":
    unittest.main()
