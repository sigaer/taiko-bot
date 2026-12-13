"""Render one private Owner comparison with no identifier or source rows."""
import argparse
import json
from pathlib import Path

from taiko_bot.recommendation_v3.pilot import assurance


def title(text):
    return ' '.join(text.replace('|', '｜').split())


def review(pair):
    output = ['# 综合提分推荐对照', '',
              '同一成绩快照，当前 Rating %.5f。每行收益按该曲单独达标试算，不能直接相加。' % pair['currentRating'],
              '本页为离线候选，尚未发送给玩家。请按编号标记愿意尝试、目标调整或不感兴趣。', '',
              '## 新目标是否值得尝试？', '',
              '| 编号 | 歌曲 | 难度 | 当前最高分 | 主目标 | 达到后收益 | 把握 | 稳步 / 进阶 | 理由 |',
              '|---|---|---|---:|---:|---:|---|---|---|']
    for i, row in enumerate(pair['candidate'], 1):
        main = row['main']
        difficulty = ('鬼' if row['key'][1] == 4 else '里') + str(row['chart']['stars'])
        current = f"{row['currentScore']:,}" if row['currentScore'] else '首次挑战预测'
        tiers = ' / '.join(f"{row[k]['score']:,}" if row[k] else '—' for k in ('stable', 'stretch'))
        output.append(f"| V3-{i:02} | {title(row['title'])} | {difficulty} | {current} | {main['score']:,} | "
                      f"+{main['rating']['gain']:.5f} | {assurance(row)} | {tiers} | {row['prediction']['reason']} |")
    output.extend(['', '## 原版推荐哪些谱面？', '', '原版使用判定精度目标，不能唯一换算为总分。',
                   '', '| 编号 | 歌曲 | 难度 | 当前精度 | 原目标精度 | 达到后收益 |',
                   '|---|---|---|---:|---:|---:|'])
    for i, row in enumerate(pair['v2'], 1):
        difficulty = '鬼' if row['level'] == 4 else '里'
        output.append(f"| V2-{i:02} | {title(row['title'])} | {difficulty} | {row['accuracy']:.2%} | "
                      f"{row['target_accuracy']:.2%} | +{row['rating_gain']:.5f} |")
    return '\n'.join(output) + '\n'


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('candidate', type=Path)
    cli.add_argument('output', type=Path)
    args = cli.parse_args()
    text = review(json.loads(args.candidate.read_bytes()))
    with args.output.open('x') as destination:
        args.output.chmod(0o600)
        destination.write(text)
