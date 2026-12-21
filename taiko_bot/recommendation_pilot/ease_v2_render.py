"""The ease recommendation in the hosts' existing recommendation table.

Each row names the goal: the accuracy that adds the gain, beside the current
one. The six-dimension margins only choose and order the rows and are not
shown. The index is the place in the list, as in the table it replaces, and is
not a success probability.
"""
from taiko_bot.overall_rating_render import OverallRatingRenderer


def display_row(row, *, index, count):
    score = 100. if count <= 1 else 100. * (count - 1 - index) / (count - 1)
    return dict(
        current_accuracy='未游玩' if row['is_unplayed'] else f"{row['accuracy'] * 100:.2f}%",
        target_accuracy=f"{row['target_accuracy'] * 100:.2f}%",
        recommendation_index=f'{score:.1f}')


class EaseRatingRenderer(OverallRatingRenderer):
    def _columns(self):
        return [('难度', 96), ('ID', 92), ('星级', 92), ('曲名', 720),
                ('当前精度', 200), ('目标精度', 200), ('推荐指数', 208)]

    def _row_values(self, row, *, title_text, star_text, recommend_index):
        values = display_row(row, index=self._positions[id(row)],
                             count=len(self.context.recommendations))
        # The hosts' star table lists Oni and Ura; a Hard row carries its own.
        if str(star_text) == '-':
            star_text = row.get('stars', '-')
        return [str(row['song_id']), str(star_text), title_text, values['current_accuracy'],
                values['target_accuracy'], values['recommendation_index']]
