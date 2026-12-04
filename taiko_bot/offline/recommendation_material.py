"""Refresh the shared index after catalog updates without affecting Bot availability."""
import json
import logging
import os
from pathlib import Path
import subprocess
import sys

LOG = logging.getLogger(__name__)


def refresh_after_catalog_update(root):
    command = [sys.executable, '-I', '-B', '-m', 'taiko_bot.portfolio.catalog_material', '--prepare']
    state = os.getenv('TAIKO_R21_STATE')
    if state:
        command += ['--state', state, '--songs', str(Path(root) / 'songs')]
    else:
        # Reuse the Bot's configuration, including its systemd drop-ins.
        command += ['--service', 'taiko-bot.service']
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=600, check=True)
        report = json.loads(result.stdout.splitlines()[-1])
        LOG.info('推荐索引自动维护: %s', report.get('maintenance', {}))
        return report.get('maintenance', {})
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as error:
        LOG.warning('推荐索引维护未完成，保留上一份完整索引: %s', type(error).__name__)
        return dict(status='retained', reason=type(error).__name__)
