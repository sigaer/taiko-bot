"""Wrap ruled correspondence without breaking a course, a score or a title's brackets."""
import re

_CLOSING = tuple('，。、！？：；）》」…')
_OPENING = tuple('「《（')
_TAIL = re.compile(r'(?:[\x21-\x7e]+|.)\s*$')


def wrap(c, text, size, weight, width):
    """No line starts with closing punctuation, and none is left with a lone unit such as 分."""
    lines = c.wrap(text, size, weight, width)
    for index in range(1, len(lines)):
        if lines[index - 1][-1:] in _OPENING:
            lines[index - 1], lines[index] = lines[index - 1][:-1], lines[index - 1][-1] + lines[index]
        while (lines[index][:1] in _CLOSING or index == len(lines) - 1 and len(lines[index].strip()) < 3) and lines[index]:
            token = _TAIL.search(lines[index - 1])
            if not token or not token.start():
                break
            space = ' ' if lines[index - 1].endswith(' ') or token[0].isascii() and lines[index][0] == '分' else ''
            lines[index] = token[0].strip() + space + lines[index]
            lines[index - 1] = lines[index - 1][:token.start()].rstrip()
    return lines


_SONG = re.compile(r'《[^》\n]+》(?P<course>（[^（）\n]{1,4}谱(?: · \d{1,2}★)?）。)')


def written_lines(c, text, size, weight, width):
    """Keep the chart, its course and the result legible on ruled paper."""
    match = _SONG.search(text) if '》（' in text else None
    if match and c.measure(text, size, weight) > width:
        heading = text[:match.end()]
        # A short title can often stay on the date line with a very
        # small adjustment. Keep the score at normal body size.
        for fit in range(size, size - 3, -1):
            if c.measure(heading, fit, weight) <= width:
                yield heading, fit
                break
        else:
            if c.measure(match[0], size, weight) <= width:
                yield from ((s, size) for s in wrap(c, text[:match.start()], size, weight, width))
                yield match[0], size
            else:
                # When an unbroken Latin title takes the full line, the
                # two brackets can still join it during punctuation repair.
                title = wrap(c, text[:match.start('course')], size, weight, width - 2 * size)
                if c.measure(title[-1] + match['course'], size, weight) <= width:
                    title[-1] += match['course']
                else:
                    title.append(match['course'])
                yield from ((s, size) for s in title)
        text = text[match.end():]
    if text:
        yield from ((s, size) for s in wrap(c, text, size, weight, width))
