"""Register once under the existing Taiko runtime package."""
from importlib import import_module
from nonebot import require
require('taiko_bot.runtime.public')
require('taiko_bot.runtime.player.entry')
from ..public.config import profile
for name in ('compat', 'draw_guess', 'cover'):
    import_module(f'.{profile()}.{name}', __package__)
if profile() == 'center':
    import_module('.center.absorb', __package__)
