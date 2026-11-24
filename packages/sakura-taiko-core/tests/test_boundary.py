import ast
from pathlib import Path
import unittest

class BoundaryTests(unittest.TestCase):
    def test_runtime_has_no_framework_network_storage_or_ui_dependencies(self):
        allowed={'__future__','math','typing','dataclasses','functools','heapq','re','copy','datetime','statistics','csv','hashlib','io','types','unicodedata','html','pathlib','bs4','urllib','sakura_taiko_contract'}
        banned_calls={'open','print','exec','eval','__import__','now','today','read_text','read_bytes','write_text','write_bytes','load_v2_snapshot','load_rating_config','get_settings'}
        root=Path(__file__).resolve().parents[1]/'core'
        for file in root.rglob('*.py'):
            tree=ast.parse(file.read_text())
            for node in ast.walk(tree):
                if isinstance(node,ast.Import):
                    for alias in node.names:
                        self.assertIn(alias.name.split('.')[0],allowed,str(file))
                        self.assertNotEqual(alias.name,'pathlib','only PurePosixPath value operations are allowed')
                if isinstance(node,ast.ImportFrom) and node.level==0:
                    self.assertIn((node.module or '').split('.')[0],allowed,str(file))
                    if node.module and node.module.startswith('urllib'): self.assertEqual(node.module,'urllib.parse')
                    if node.module=='pathlib':self.assertEqual([alias.name for alias in node.names],['PurePosixPath'])
                if isinstance(node,ast.Call):
                    called=getattr(node.func,'id',getattr(node.func,'attr',''))
                    self.assertNotIn(called,banned_calls,str(file))
