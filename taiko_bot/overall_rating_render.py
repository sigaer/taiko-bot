"""Compact overall recommendations in the hosts' existing recommendation UI."""
from taiko_application.score import RecommendationRenderer

COURSES = {4: '鬼', 5: '里'}
CLIENT_HEADERS = ('No', 'ID', '曲名', '难度', '精度', '推荐指数')
CLIENT_WIDTHS = (.052, .078, .44, .12, .14, .17)


def display_row(row, *, index, count):
    # Preserve the selected order, including its preference for smaller steps.
    # The displayed index is a relative priority, not a success probability.
    score = 100. if count <= 1 else 100. * (count - 1 - index) / (count - 1)
    return dict(current_accuracy=f"{row['accuracy'] * 100:.2f}%",
                recommendation_index=f'{score:.1f}',
                course=f"{COURSES[row['level']]} {row['stars']}星")


def client_values(row):
    return [row['no'], row['song_id'], row['name'], row['course'],
            row['current_accuracy'], row['recommendation_index']]


class OverallRatingRenderer(RecommendationRenderer):
    """Use the shared drawing pipeline with a compact recommendation table."""

    def __init__(self, context):
        super().__init__(context)
        self._positions = {id(row): i for i, row in enumerate(context.recommendations)}

    def _columns(self):
        return [('难度', 96), ('ID', 92), ('星级', 92), ('曲名', 800),
                ('精度', 240), ('推荐指数', 288)]

    def _row_values(self, row, *, title_text, star_text, recommend_index):
        values = display_row(row, index=self._positions[id(row)],
                             count=len(self.context.recommendations))
        return [str(row['song_id']), str(star_text), title_text,
                values['current_accuracy'], values['recommendation_index']]

    def _cell_color(self, col_offset, **_):
        return (59, 62, 66, 248)
