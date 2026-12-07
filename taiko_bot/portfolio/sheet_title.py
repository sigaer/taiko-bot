"""Two-line chart titles measured in the same fonts used to paint the sheet."""
import re
import unicodedata


def _prefix(text, font, width, measure):
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if measure(text[:mid], font) <= width:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _split(text, cut):
    if cut == len(text):
        return text, ''
    # Keep a Latin word together when there is a preceding break. A single
    # overlong word still wraps, just as an unspaced Japanese title does.
    if cut and re.match(r'[a-zA-Z0-9]', text[cut]) and re.match(r'[a-zA-Z0-9]', text[cut - 1]):
        start = re.search(r'[a-zA-Z0-9]+$', text[:cut]).start()
        if start:
            cut = start
    while cut > 1 and (text[cut] in '，。！？、：；）」』】〉》.,!?:;)' or
                       text[cut-1] in '（「『【〈《(' or unicodedata.combining(text[cut])):
        cut -= 1
    return text[:cut].rstrip(), text[cut:].lstrip()


def title_lines(text, width, fonts, measure):
    for font in fonts:
        if measure(text, font) <= width:
            return (text,), font
    for font in fonts:
        cut = _prefix(text, font, width, measure)
        first, rest = _split(text, cut)
        if measure(rest, font) <= width:
            return (first, rest), font
    cut = _prefix(rest, font, width - measure('…', font), measure)
    return (first, rest[:cut].rstrip() + '…'), font
