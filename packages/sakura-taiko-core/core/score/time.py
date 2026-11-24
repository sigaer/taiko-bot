"""Score timestamp classifications; imported values are not play instants."""
import re

def is_manual_import_timestamp(value):
    return bool(re.match(r'^2765[-/]0?1[-/]0?1(?:[ T]|$)',str(value or '').strip()))
