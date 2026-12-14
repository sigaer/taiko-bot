"""Select exactly one source for the installed business rules."""
from importlib.resources import files
import json
import os


def read(name):
    if 'TAIKO_DA2_RUN_ID' in os.environ:
        from da2.growth_rules import rule
        return rule(name)
    return json.loads(files(__package__).joinpath(name).read_text(encoding='utf-8'))
