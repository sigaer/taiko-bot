"""One prewritten line and what has to be true before 真希奈 may say it."""
from dataclasses import dataclass
import re

DAY = 86_400
FALLBACK = '想从哪一首开始？我陪你挑。'
# Said only when a page asks for a line by itself and a fact is missing or too
# long. On these pages an invitation to pick a song would answer nobody.
FALLBACKS = dict.fromkeys(('week_letter_open', 'month_open', 'season_open', 'anniversary_letter'), '这一页，慢慢看就好。')
FALLBACKS |= dict.fromkeys(('week_letter_close', 'month_close', 'season_close'), '就写到这里。')
FALLBACKS |= dict.fromkeys(('memory_card', 'recall', 'compare'), '这一页我好好收着。')
FALLBACKS |= dict.fromkeys(('shop_browse', 'shop_bought', 'equipped', 'collection_goal'), '慢慢看，不着急。')
FALLBACKS |= dict.fromkeys(('nickname', 'nickname_off'), '好，我记住了。')
_COUNTS = frozenset(('charts', 'days', 'delta', 'weeks', 'gap', 'steps', 'level', 'years', 'months', 'golds',
                    'goals', 'crowns', 'together_days', 'done'))
_NUMBER = re.compile(r'(?:[1-9][0-9]*|[1-9][0-9]{0,2}(?:,[0-9]{3})+)')


def _known(field, value):
    if field in _COUNTS:
        return type(value) is int and value > 0 or isinstance(value, str) and bool(_NUMBER.fullmatch(value))
    if isinstance(value, str):
        return bool(value.strip())
    return isinstance(value, int) and value > 0


@dataclass(frozen=True, slots=True)
class Line:
    id: str
    scene: str
    text: str
    required: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    minimum: int = 1
    maximum: int = 10
    cooldown: int = DAY
    length: int = 42
    fallback: str = FALLBACK

    def known(self, facts):
        # Zero golds is nothing to mention, and a table is not something she can say.
        return all(_known(field, facts.get(field)) for field in self.required)

    def render(self, facts):
        """The finished sentence, or '' when a fact is missing or a long name would overflow the page."""
        if not self.known(facts):
            return ''
        values = {name: facts.get(name) or '' for name in (*self.required, *self.optional)}
        result = self.text.format(**values)
        return result if len(result) <= self.length else ''

    def say(self, facts):
        return self.render(facts) or self.fallback


def lines(scene, texts, *required, minimum=1, maximum=10, cooldown=DAY, optional=(), length=42, issue='r22'):
    # The explicit local keys stay stable when an editor rearranges the lines.
    return tuple(Line(f'{issue}.{scene}.{key}', scene, text, required, optional, minimum, maximum, cooldown, length,
                      FALLBACKS.get(scene, FALLBACK)) for key, text in texts.items())


def staged(scene, stages, *required, **options):
    """{bond level: {key: text}}. What a stage unlocks stays available afterwards."""
    return tuple(line for level, texts in stages.items()
                 for line in lines(scene, texts, *required, minimum=level, cooldown=3 * DAY, **options))
