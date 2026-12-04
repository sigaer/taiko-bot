"""The real scheduled job always attempts isolated index maintenance last."""
import ast
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from taiko_bot.offline import recommendation_material as hook


class DailyMaintenanceTests(unittest.TestCase):
    def test_uses_existing_bot_state_without_a_second_configuration(self):
        with patch.dict(hook.os.environ, {}, clear=True), patch.object(hook.subprocess, 'run', return_value=
                SimpleNamespace(stdout='{"maintenance":{"status":"updated"}}')) as run:
            self.assertEqual(hook.refresh_after_catalog_update('/synthetic')['status'], 'updated')
        self.assertIn('--prepare', run.call_args.args[0])
        self.assertEqual(run.call_args.args[0][-2:], ['--service', 'taiko-bot.service'])
        self.assertEqual(run.call_args.kwargs['timeout'], 600)

    def test_explicit_state_and_failed_child_preserve_recommendation_availability(self):
        with patch.dict(hook.os.environ, {'TAIKO_R21_STATE': '/synthetic/state'}), \
                patch.object(hook.subprocess, 'run', side_effect=subprocess.TimeoutExpired('synthetic', 600)) as run:
            self.assertEqual(hook.refresh_after_catalog_update('/synthetic')['status'], 'retained')
        self.assertEqual(run.call_args.args[0][-4:], ['--state', '/synthetic/state', '--songs', '/synthetic/songs'])

    def test_scheduled_success_and_failure_both_attempt_index_maintenance(self):
        # Compile the actual registered job, excluding its network-heavy module setup.
        source = Path(hook.__file__).with_name('song_update_task.py')
        function = next(node for node in ast.parse(source.read_text()).body
                        if isinstance(node, ast.FunctionDef) and node.name == '_scheduled_update_job')
        for failure in (False, True):
            events = []
            def update(**kwargs):
                events.append('catalog')
                if failure:
                    raise OSError('synthetic catalog failure')
            namespace = dict(__package__='taiko_bot.offline', logger=Mock(), update_taiko_music=update,
                             ROOT_DIR=Path('/synthetic'))
            exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), 'exec'), namespace)
            with patch.object(hook, 'refresh_after_catalog_update', side_effect=lambda root: events.append('index')):
                namespace['_scheduled_update_job']()
            self.assertEqual(events, ['catalog', 'index'])
