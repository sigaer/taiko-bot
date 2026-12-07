"""Total-Rating table data, using each host's existing recommendation UI."""
from taiko_application.score import RecommendationRenderer

COURSES = {4: '鬼', 5: '里'}
CLIENT_HEADERS = ('No', 'ID', '曲名', '难度', '当前准确率', '目标准确率',
                  '提分档位', '综合提升', '达到后Rating')
CLIENT_WIDTHS = (.052, .065, .30, .075, .10, .10, .08, .11, .118)


def display_row(row):
    return dict(current_accuracy=f"{row['accuracy'] * 100:.3f}%",
        target_accuracy=f"{row['target_accuracy'] * 100:.3f}%",
        tier=f"+{row['accuracy_step'] * 100:g} 百分点",
        gain=f"+{row['rating_gain']:.6f}", after=f"{row['target_rating']:.6f}",
        course=f"{COURSES[row['level']]} {row['stars']}星")


def client_values(row):
    return [row['no'], row['song_id'], row['name'], row['course'], row['current_accuracy'],
            row['target_accuracy'], row['tier'], row['gain'], row['after']]


class OverallRatingRenderer(RecommendationRenderer):
    """Only columns/values differ; background, profile, icons and drawing are shared."""

    def _columns(self):
        return [('难度', 96), ('ID', 92), ('星级', 92), ('曲名', 440),
                ('当前准确率', 160), ('目标准确率', 160), ('提分档位', 140),
                ('综合提升', 180), ('达到后Rating', 248)]

    def _row_values(self, row, *, title_text, star_text, recommend_index):
        values = display_row(row)
        return [str(row['song_id']), str(star_text), title_text, values['current_accuracy'],
                values['target_accuracy'], values['tier'], values['gain'], values['after']]

    def _cell_color(self, col_offset, **_):
        return (32, 116, 85, 255) if col_offset == 7 else (59, 62, 66, 248)
