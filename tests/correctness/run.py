"""Synthetic, database-free regression runner; execute via Viewer run_qa.sh.

Usage: production-python -I tests/correctness/run.py [--installed-core] [--dimensions-only]
The selected checkout supplies Bot/Application, never production account data.
"""
import ast
import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'packages/taiko-application/src'))
INSTALLED = '--installed-core' in sys.argv
if not INSTALLED:
    package = ROOT / 'packages/sakura-taiko-core/core'
    spec = importlib.util.spec_from_file_location('sakura_taiko_core', package / '__init__.py', submodule_search_locations=[str(package)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
from sakura_taiko_core.recommendation import candidates
from sakura_taiko_core.models.calculation import SongStats
from taiko_application.recommendation_dimensions import ORDINARY_BASES, normalize_recommendation_basis, recommendation_core_key
from taiko_application.query.recommendation import project_ordinary_recommendations
from taiko_application.query.context import RecommendationContext


def chart(song_id, level=4, **extra):
    return dict(id=song_id, level=level, song_name=f'Chart {song_id}', score=10, combo=100,
                **{'复合处理': 10, '平均密度': 10, '瞬间密度': 10, '叩き分け': 10, 'BPM变化': 0}, **extra)


def stats(song_id, value=10, level=4):
    return SongStats(title=f'Chart {song_id}', song_id=song_id, level=level,
                     rating=value, daigouryoku=value, stamina=value, speed=value,
                     accuracy_power=value, rhythm=value, complex=value, great=50, good=0, bad=50)


def adapter(relative, overrides=None):
    """Execute the actual host boundary with synthetic providers (no import-time IO)."""
    tree = ast.parse((ROOT / relative).read_text())
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'recommend_songs')
    function.decorator_list = []  # Scope tested separately; this bridge isolates the host body.
    namespace = dict(recommendation_core_key=recommendation_core_key, domain_candidates=candidates,
                     _candidates=candidates, identity_inputs=lambda: ({}, {}),
                     load_recommendation_chart_keys=lambda *args: {(i,4) for i in range(1,31)},
                     load_on_shelf_song_ids=lambda: set(range(1,31)),
                     get_settings=lambda: types.SimpleNamespace(root_dir=Path('/unused')),
                     _domain=types.SimpleNamespace(rating_identity_inputs=lambda: ({},{}), visibility_inputs=lambda **kwargs: set(range(1,31))))
    namespace.update(overrides or {})
    exec(compile(ast.Module(body=[function], type_ignores=[]), relative, 'exec'), namespace)
    return namespace['recommend_songs']


class DimensionContract(unittest.TestCase):
    def test_all_public_dimensions_against_real_core_and_projection(self):
        for basis in ORDINARY_BASES:
            with self.subTest(basis=basis):
                result=candidates.recommend_songs([stats(i) for i in range(1,21)],
                    {str(i):chart(i) for i in range(1,31)}, [(10,10)], recommendation_core_key(basis), 5)
                self.assertTrue(result)
                payload=project_ordinary_recommendations(RecommendationContext(rows=result,basis=basis))
                self.assertEqual(payload['basis'],basis)
                self.assertGreater(payload['items'][0]['candidateIndicator'],0)

    def test_alias_and_rejection(self):
        self.assertEqual(normalize_recommendation_basis('daigouryoku'),'big_song')
        self.assertEqual(recommendation_core_key('big_song'),'daigouryoku')
        for invalid in ['',None,[],{},'BIG_SONG',' big_song','unknown']:
            with self.subTest(value=invalid), self.assertRaises(ValueError): recommendation_core_key(invalid)

    def test_actual_host_boundaries(self):
        profiles=['taiko_bot/offline/score_calculator.py','taiko_bot/runtime/player/center/recommendation_support/score_calculator.py']
        profiles.append('taiko_bot/runtime/player/client/recommendation_support/score_calculator.py')
        for path in profiles:
            for basis in (*ORDINARY_BASES,'daigouryoku'):
                with self.subTest(path=path,basis=basis):
                    rows=adapter(path)([stats(i) for i in range(1,21)],{str(i):chart(i) for i in range(1,31)},[(10,10)],basis,5)
                    self.assertEqual(len(rows),5)
                    self.assertEqual({(r['song_id'],r['level']) for r in rows},{(i,4) for i in range(21,26)})

    def test_command_aliases_normalize_to_public_contract(self):
        import re
        from taiko_application.commands.models import CommandContext
        from taiko_application.commands.recommendation import prepare_recommendation
        for profile in ('center','client'):
            namespace={}
            exec((ROOT/f'taiko_bot/runtime/player/{profile}/recommendation_support/aliases.py').read_text(),namespace)
            ports=types.SimpleNamespace(DIM_MAP=namespace['DIM_MAP'],TAIKOREC_COMMAND_EXTRACT_RE=re.compile(r'^taikorec\s*(.*)$'),parse_target_recommendation_request=lambda x:(None,None,None),target_recommendation_displays=lambda:'')
            for basis in (*ORDINARY_BASES,'daigouryoku','大歌力'):
                request=prepare_recommendation(CommandContext(text=f'taikorec {basis}',profile=profile),ports)
                self.assertEqual(request.basis,'big_song' if basis in ('大歌力','daigouryoku') else basis)


if __name__ == '__main__':
    import sakura_taiko_core
    print('Core loaded:',sakura_taiko_core.__file__)
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(DimensionContract)
    if '--dimensions-only' not in sys.argv:
        extra=ROOT/'tests/correctness/catalog.py'
        if extra.exists():
            # Share factories without importing this script a second time.
            ns=globals().copy();exec(compile(extra.read_text(),str(extra),'exec'),ns)
            suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(ns['CatalogAvailability']))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful())
