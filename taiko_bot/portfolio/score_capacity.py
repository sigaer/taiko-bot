"""Limit scoring concurrency to the current worker's Linux CPU budget."""
import logging
import os
from pathlib import Path

LOG = logging.getLogger(__name__)
SETTING = 'TAIKO_RECOMMENDATION_WORKERS'


def _quota(directory, unified):
    if unified:
        limit = directory / 'cpu.max'
        if not limit.exists():
            return None
        quota, period = limit.read_text().split()
        if quota == 'max':
            return None
    else:
        quota = (directory / 'cpu.cfs_quota_us').read_text().strip()
        if quota == '-1':
            return None
        period = (directory / 'cpu.cfs_period_us').read_text()
    if int(period) <= 0 or int(quota) <= 0:
        raise ValueError('invalid cpu quota')
    return max(1, int(quota) // int(period))


def cpu_capacity(proc=Path('/proc/self'), affinity=None):
    """Apply the tightest visible ancestor quota, including systemd slices."""
    capacity = len(os.sched_getaffinity(0)) if affinity is None else affinity
    groups = {}
    for line in (proc / 'cgroup').read_text().splitlines():
        _, controllers, path = line.split(':', 2)
        for name in controllers.split(','):
            groups[name] = Path(path)
    unified = 'cpu' not in groups
    group = groups['' if unified else 'cpu']
    if '..' in group.parts or not group.is_absolute():
        return 1
    for line in (proc / 'mountinfo').read_text().splitlines():
        info, filesystem = line.split(' - ', 1)
        kind, _, options = filesystem.split()[:3]
        if unified:
            if kind != 'cgroup2':
                continue
        elif kind != 'cgroup' or 'cpu' not in options.split(','):
            continue
        root, mount = map(Path, info.split()[3:5])
        # A container may expose its own cgroup as /.
        relative = group.relative_to(root) if group.is_relative_to(root) else group.relative_to('/')
        directory = mount / relative
        if not directory.is_dir():
            return 1
        while True:
            quota = _quota(directory, unified)
            if quota is not None:
                capacity = min(capacity, quota)
            if directory == mount:
                return capacity
            directory = directory.parent
    return 1


def worker_count(*, large_batch=False):
    configured = os.environ.get(SETTING, '').strip()
    if configured and configured not in ('1', '2', '4'):
        LOG.warning('Invalid %s, using serial scoring', SETTING)
        return 1
    if configured == '1':
        return 1
    try:
        available = cpu_capacity()
    except (OSError, KeyError, ValueError, AttributeError):
        return 1
    if large_batch and not configured and available >= 8:
        return 6  # leave a CPU each for the parent and other services
    budget = min(available, int(configured)) if configured else available // 2
    return 4 if budget >= 4 else 2 if budget >= 2 else 1
