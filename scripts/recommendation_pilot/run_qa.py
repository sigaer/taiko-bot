"""Run under the existing memory wrapper; all test data is synthetic and isolated."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT), str(ROOT / 'packages/taiko-application/src'),
               str(ROOT / 'tests/recommendation_pilot'), str(Path(__file__).parent)]
# Exercise the unchanged Core source bundled at this exact candidate revision.
spec = importlib.util.spec_from_file_location('sakura_taiko_core', ROOT / 'packages/sakura-taiko-core/core/__init__.py',
    submodule_search_locations=[str(ROOT / 'packages/sakura-taiko-core/core')])
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
scratch = Path(os.environ['QA_RUN_TMPDIR'])
for name in ('TAIKO_CENTER_ROOT', 'TAIKO_RUNTIME_ROOT', 'TAIKO_STORAGE_DIR', 'TAIKO_USERDATA_DIR'):
    os.environ[name] = str(scratch / name)
os.environ['TAIKO_RUNTIME_ENV_FILE'] = str(scratch / 'absent.env')
violations = []
def guard(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo', 'subprocess.Popen'):
        violations.append(event)
        raise AssertionError('Network/process access forbidden in pilot QA')
    if event == 'open' and isinstance(args[0], (str, bytes)):
        path = Path(os.fsdecode(args[0])).resolve()
        protected = ('/home/sigaer/taiko', '/home/sigaer/git', '/etc/taiko', '/root/.ossutil')
        if any(str(path).startswith(p) for p in protected) and not path.is_relative_to(Path(os.environ['QA_RUN_DIR'])):
            violations.append(str(path))
            raise AssertionError('Production data read/write forbidden')
sys.addaudithook(guard)
patterns = ('test_feedback_evaluation.py', 'test_host.py') if '--bot-only' in sys.argv else ('test_*.py',)
if '--handoff-only' in sys.argv:
    patterns = ('test_agent_handoff.py', 'test_contract.py', 'test_host.py')
if '--optimization-only' in sys.argv:
    patterns = ('test_baseline.py', 'test_optimization.py', 'test_actionability_r11.py',
                'test_evaluation_r11.py', 'test_host.py', 'test_feedback_evaluation.py', 'test_agent_handoff.py')
if '--evaluation-r11-only' in sys.argv:
    patterns = ('test_evaluation_r11.py', 'test_real_owner_review.py')
if '--matching-r11-only' in sys.argv:
    patterns = ('test_optimization.py',)
if '--r11-only' in sys.argv:
    patterns = ('test_optimization.py', 'test_actionability_r11.py', 'test_evaluation_r11.py', 'test_host.py')
if '--r12-only' in sys.argv:
    patterns = ('test_review_adapter_r12.py', 'test_cohort_evidence_r12.py',
                'test_training_value_r12.py', 'test_decision_r12.py',
                'test_refinement_bot_r12.py', 'test_baseline.py', 'test_host.py',
                'test_feedback_evaluation.py', 'test_evaluation_r11.py')
if '--r12-unit-only' in sys.argv:
    patterns = ('test_review_adapter_r12.py', 'test_cohort_evidence_r12.py',
                'test_training_value_r12.py', 'test_decision_r12.py', 'test_refinement_bot_r12.py')
if '--r13-only' in sys.argv:
    patterns = ('test_six_dimension_r13.py', 'test_technical_features_r13.py',
                'test_training_match_r13.py', 'test_adaptive_discovery_r13.py',
                'test_adaptive_bot_r13.py', 'test_baseline.py', 'test_refinement_bot_r12.py',
                'test_decision_r12.py', 'test_host.py', 'test_feedback_evaluation.py')
if '--r13-unit-only' in sys.argv:
    patterns = ('test_six_dimension_r13.py', 'test_technical_features_r13.py',
                'test_training_match_r13.py', 'test_adaptive_discovery_r13.py', 'test_adaptive_bot_r13.py')
if '--r14-unit-only' in sys.argv or '--r14-only' in sys.argv:
    patterns = ('test_rating_mapping_r14.py', 'test_chart_mapping_r14.py', 'test_cohort_query_r14.py',
                'test_reverse_target_r14.py', 'test_cohort_models_r14.py', 'test_cohort_bot_r14.py')
    if '--r14-only' in sys.argv:
        patterns += ('test_baseline.py', 'test_agent_handoff.py', 'test_cohort_evidence_r12.py',
                     'test_adaptive_discovery_r13.py', 'test_adaptive_bot_r13.py', 'test_host.py')
if '--r15-unit-only' in sys.argv or '--r15-only' in sys.argv:
    patterns = ('test_agent_intake_r15.py', 'test_cohort_query_r15.py', 'test_cohort_models_r15.py',
                'test_cohort_bot_r15.py', 'test_candidate_pool_r15.py')
    if '--r15-only' in sys.argv:
        patterns += ('test_baseline.py', 'test_cohort_query_r14.py', 'test_cohort_models_r14.py',
                     'test_cohort_bot_r14.py', 'test_adaptive_discovery_r13.py', 'test_host.py')
if '--r16-unit-only' in sys.argv or '--r16-only' in sys.argv:
    patterns = ('test_target_context_r16.py', 'test_personal_prediction_r16.py',
                'test_composition_r16.py', 'test_cohort_models_r16.py', 'test_cohort_bot_r16.py')
    if '--r16-only' in sys.argv:
        patterns += ('test_baseline.py', 'test_actionability_r11.py', 'test_cohort_models_r15.py',
                     'test_cohort_bot_r15.py', 'test_adaptive_discovery_r13.py', 'test_host.py')
if '--r17-only' in sys.argv:
    patterns = ('test_snapshot_r17.py', 'test_evidence_r17.py', 'test_render_r17.py', 'test_comparison_r17.py',
                'test_replay_r17.py', 'test_material_r17.py', 'test_baseline.py', 'test_target_context_r16.py', 'test_actionability_r11.py')
if '--r17-material-only' in sys.argv:
    patterns = ('test_material_r17.py', 'test_render_r17.py', 'test_snapshot_r17.py')
if '--r171-only' in sys.argv:
    patterns = ('test_refinement_r171.py', 'test_render_r171.py', 'test_catalog_scope_r171.py', 'test_inputs_r171.py', 'test_baseline.py',
                'test_cohort_models_r16.py', 'test_target_context_r16.py', 'test_actionability_r11.py')
if '--r171-inputs-only' in sys.argv:
    patterns = ('test_catalog_scope_r171.py', 'test_inputs_r171.py')
if '--r171-render-only' in sys.argv:
    patterns = ('test_render_r171.py',)
if '--r172-only' in sys.argv:
    patterns = ('test_local_cohort_r172.py', 'test_local_userdata_r172.py',
                'test_local_evidence_r172.py', 'test_population_r172.py',
                'test_render_r172.py',
                'test_baseline.py', 'test_refinement_r171.py', 'test_actionability_r11.py')
if '--r172-reader-only' in sys.argv:
    patterns = ('test_local_userdata_r172.py',)
if '--r172-math-only' in sys.argv:
    patterns = ('test_local_cohort_r172.py',)
if '--r172-evidence-only' in sys.argv:
    patterns = ('test_local_evidence_r172.py',)
suite = unittest.TestSuite()
if '--r173-only' in sys.argv:
    patterns = ('test_pb_r173.py', 'test_pb_bot_r173.py', 'test_baseline.py', 'test_actionability_r11.py', 'test_host.py')
if '--r18-only' in sys.argv:
    patterns = ('test_v1_prediction_r18.py', 'test_v2_prediction_r18.py', 'test_pb_r173.py', 'test_cross_validation_r18.py', 'test_rhythm_patterns_r18.py',
                'test_personal_rhythm_r18.py', 'test_target_selector_r18.py',
                'test_pb_bot_r18.py', 'test_host.py', 'test_baseline.py', 'test_actionability_r11.py')
if '--r19-only' in sys.argv:
    patterns = ('test_intelligence_r19.py', 'test_rhythm_patterns_r18.py',
                'test_v1_prediction_r18.py', 'test_v2_prediction_r18.py',
                'test_baseline.py', 'test_actionability_r11.py')
    # Suppress historical report generation using its existing guard.
    sys.argv.append('--r18-only')
if '--r191-only' in sys.argv:
    patterns = ('test_acceptance_r191.py', 'test_intelligence_r19.py',
                'test_baseline.py', 'test_actionability_r11.py')
    sys.argv.append('--r18-only')
if '--display-capacity-only' in sys.argv:
    patterns = ('test_r3_display_capacity.py',)
    sys.argv.append('--r18-only')
if '--report-only' not in sys.argv:
    for pattern in patterns:
        suite.addTests(unittest.defaultTestLoader.discover(str(ROOT / 'tests/recommendation_pilot'), pattern=pattern))
result = unittest.TextTestRunner(verbosity=2).run(suite)
if result.wasSuccessful() and not violations and {'--optimization-only', '--evaluation-r11-only', '--r11-only'}.intersection(sys.argv):
    from evaluate_r11 import build_report
    report = build_report()
    (Path(os.environ['QA_EVIDENCE_DIR']) / 'optimization-comparison.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    if '--write-r11-report' in sys.argv:
        from evaluate_r11 import write_reports
        write_reports(ROOT / 'docs/recommendation-optimization')
if result.wasSuccessful() and not violations and not {'--r18-only', '--r173-only', '--bot-only', '--handoff-only', '--optimization-only', '--evaluation-r11-only', '--matching-r11-only', '--r11-only', '--r12-only', '--r12-unit-only', '--r13-only', '--r13-unit-only', '--r14-only', '--r14-unit-only', '--r15-only', '--r15-unit-only', '--r16-only', '--r16-unit-only', '--r17-only', '--r17-material-only', '--r171-only', '--r171-inputs-only', '--r171-render-only', '--r172-only', '--r172-reader-only', '--r172-math-only', '--r172-evidence-only'}.intersection(sys.argv):
    from evaluate import build_report
    report = build_report()
    (Path(os.environ['QA_EVIDENCE_DIR']) / 'comparison.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
print(json.dumps(dict(testsRun=result.testsRun, failures=len(result.failures), errors=len(result.errors), guardViolations=len(violations))))
raise SystemExit(0 if result.wasSuccessful() and not violations else 1)
