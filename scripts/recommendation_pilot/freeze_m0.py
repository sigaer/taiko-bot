"""One-time evidence capture from a separately exported, pinned main Core tree."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[2]
frozen = Path(sys.argv[1])
sys.path[:0] = [str(root), str(root / 'tests/recommendation_pilot')]
core = frozen / 'packages/sakura-taiko-core/core'
spec = importlib.util.spec_from_file_location('sakura_taiko_core', core / '__init__.py', submodule_search_locations=[str(core)])
module = importlib.util.module_from_spec(spec); sys.modules[spec.name] = module; spec.loader.exec_module(module)
from test_baseline import baseline_cases
files = ['recommendation/candidates.py', 'recommendation/center.py', 'recommendation/selection.py',
         'recommendation/estimator.py', 'dimension/v1.py', 'rating/v1.py', 'chart/catalog.py']
manifest = dict(baseSha='ed03eb65f177e93abcf964d1fe76f8f50b14b4d2', syntheticOnly=True,
    sourceHashes={'packages/sakura-taiko-core/core/' + f: hashlib.sha256((core / f).read_bytes()).hexdigest() for f in files},
    outputHashes={c['case']: hashlib.sha256(json.dumps(c['rows'], sort_keys=True).encode()).hexdigest() for c in baseline_cases()})
path = root / 'docs/recommendation-pilot/m0-golden.json'
path.parent.mkdir(parents=True, exist_ok=True)
if path.exists(): raise SystemExit('Refusing to replace frozen M0')
path.write_text(json.dumps(manifest, indent=2) + '\n')
print('Frozen', len(manifest['outputHashes']), 'synthetic M0 cases')
