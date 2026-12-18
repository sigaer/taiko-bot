"""Run the real plugin entry with registration replaced by a recorder."""
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import patch


class AnnualRetired(unittest.TestCase):
    def test_no_registration(self):
        name = "taiko_bot.runtime.community"
        config = ModuleType("taiko_bot.runtime.public.config")
        nonebot = ModuleType("nonebot")
        nonebot.require = lambda _: None
        path = Path(__file__).resolve().parents[2] / "taiko_bot/runtime/community/community_entry.py"
        for profile in ("center", "client"):
            config.profile = lambda: profile
            with patch.dict(sys.modules, {config.__name__: config, "nonebot": nonebot}), \
                    patch("importlib.import_module") as register:
                exec(compile(path.read_bytes(), str(path), "exec"), {"__package__": name})
                self.assertEqual([x.args[0] for x in register.call_args_list],
                                 [f".{profile}.{k}" for k in ("compat", "draw_guess", "cover")])


if __name__ == "__main__":
    unittest.main()
