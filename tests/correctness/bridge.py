"""Viewer TS resolver -> Python host -> Core -> public projection, synthetic only.

Run with production Python -I via run_qa.sh; argv: Viewer checkout, Node executable.
"""
import json
import runpy
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2]
viewer = Path(sys.argv[1])
node = sys.argv[2]
ns = runpy.run_path(str(root / 'tests/correctness/run.py'), run_name='bridge_helpers')
resolver = (viewer / 'taiko_viewer/server/services/account/recommendation-dimensions.ts').as_uri()
tokens = [*ns['ORDINARY_BASES'], 'daigouryoku', '大歌力']
script = f"import {{ resolveRecommendDim }} from {json.dumps(resolver)}; console.log(JSON.stringify({json.dumps(tokens)}.map(resolveRecommendDim)));"
resolved = json.loads(subprocess.check_output([node, '--experimental-strip-types', '--input-type=module', '-e', script], text=True))
from sakura_taiko_core.chart.availability import cn_available_chart_keys
from taiko_application.query.recommendation import project_ordinary_recommendations
from taiko_application.query.context import RecommendationContext
# A merged-only Ura and a retired candidate must never reach public projection.
merged = [dict(id=i,shelf_status=0,level_4=9,level_5=10) for i in range(1,24)]
raw = [dict(id=i,shelf_status=0,level_4=9,level_5=0) for i in range(1,24)]
merged[-1]['shelf_status'] = 1
available = cn_available_chart_keys(merged, raw)
config = {str(i): ns['chart'](i) for i in range(1,24)}
config['ura'] = ns['chart'](21,5)
for result in resolved:
 basis = result['dimKey']
 for profile in ['taiko_bot/offline/score_calculator.py','taiko_bot/runtime/player/center/recommendation_support/score_calculator.py','taiko_bot/runtime/player/client/recommendation_support/score_calculator.py']:
  rows = ns['adapter'](profile, {'load_cn_available_chart_keys':lambda *args:available})([ns['stats'](i) for i in range(1,21)],config,[(10,10)],basis,20)
  payload = project_ordinary_recommendations(RecommendationContext(rows=rows,basis=basis))
  assert payload['basis'] == basis
  assert {(r['songId'],r['level']) for r in payload['items']} == {(21,4),(22,4)}
print(json.dumps({'viewerInputs':len(tokens),'hostPaths':3,'crossLayerCases':len(tokens)*3,'result':'PASS'}))
