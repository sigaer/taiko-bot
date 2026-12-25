"""真希奈's lines, written and edited by hand. The facts each scene accepts are listed in ..voice."""
from . import bonds, greetings, letters, practice, progress, shop
from .line import DAY, FALLBACK, Line

BOOK = tuple(line for part in (greetings, practice, progress, bonds, letters, shop) for line in part.LINES)
