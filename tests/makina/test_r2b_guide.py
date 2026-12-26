"""Every command in the player guide is understood by the real parser."""
from pathlib import Path
import re
import unittest

from taiko_bot.makina.qq import parse

GUIDE = Path(__file__).resolve().parents[2] / 'docs/makina/r2-commands.md'
SAMPLE = {'N': '1', 'P': '2', '[N]': '2', '[页]': '2', '[筛选]': '突破', '名字': '小林', '分类': '背景'}


class Guide(unittest.TestCase):
    def test_every_command_is_understood(self):
        unknown = parse('makina 不存在的页面')
        found = []
        for line in GUIDE.read_text(encoding='utf-8').splitlines():
            if not line.startswith('| `makina'):
                continue
            cell = line.split('|')[1]
            base = ''
            for token in re.findall(r'`([^`]+)`', cell):
                # A cell may list alternatives of the last word or words: `makina 加入清单 目标 N`／`回忆 N`.
                full = token if token.startswith('makina') else f'{base} {token}'
                base = ' '.join(token.split()[:2]) if token.startswith('makina') else base
                words = [SAMPLE.get(word, word) for word in full.split()]
                found += [' '.join(words), ' '.join(w for w, raw in zip(words, full.split())
                                                   if raw[0] != '[' and raw != 'P')]
        self.assertGreater(len(set(found)), 55)
        for text in dict.fromkeys(found):
            with self.subTest(command=text):
                command = parse(text)
                self.assertIsNotNone(command)
                self.assertNotEqual(command, unknown)
                if text.endswith(' 2'):
                    self.assertEqual(command.page, 2)

    def test_requested_usage_differs_from_a_typo_that_falls_back_to_help(self):
        usage, typo = parse('makina 用法'), parse('makina 用汰')
        self.assertEqual((usage.page_name, usage.verb), ('用法', 'view'))
        self.assertEqual((typo.page_name, typo.verb), ('用法', 'unknown'))


if __name__ == '__main__':
    unittest.main()
