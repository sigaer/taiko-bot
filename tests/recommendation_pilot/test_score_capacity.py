import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from taiko_bot.portfolio import score_capacity as capacity


class Capacity(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.proc = Path(scratch.name)
        self.root = self.proc / 'cpu'
        self.leaf = self.root / 'slice' / 'service'
        self.leaf.mkdir(parents=True)
        self.mount('0::/slice/service', 'cgroup2 cgroup rw')

    def mount(self, membership, filesystem, root='/'):
        (self.proc / 'cgroup').write_text(membership)
        (self.proc / 'mountinfo').write_text(f'30 22 0:25 {root} {self.root} rw - {filesystem}\n')

    def test_parent_and_child_quota_and_affinity(self):
        (self.root / 'slice/cpu.max').write_text('250000 100000')
        (self.leaf / 'cpu.max').write_text('max 100000')
        self.assertEqual(capacity.cpu_capacity(self.proc, 8), 2)
        self.assertEqual(capacity.cpu_capacity(self.proc, 1), 1)
        (self.leaf / 'cpu.max').write_text('50000 100000')
        self.assertEqual(capacity.cpu_capacity(self.proc, 8), 1)
        self.mount('0::/host/slice/service', 'cgroup2 cgroup rw', root='/host')
        self.assertEqual(capacity.cpu_capacity(self.proc, 8), 1)

    def test_legacy_cpu_controller(self):
        self.mount('0::/other\n2:cpu,cpuacct:/slice/service', 'cgroup cgroup rw,cpu,cpuacct')
        for path, quota in [(self.root, '-1'), (self.leaf.parent, '300000'), (self.leaf, '-1')]:
            (path / 'cpu.cfs_quota_us').write_text(quota)
            (path / 'cpu.cfs_period_us').write_text('100000')
        self.assertEqual(capacity.cpu_capacity(self.proc, 8), 3)

    def test_worker_ceiling_and_automatic_headroom(self):
        for limit, expected in [('', [1, 1, 1, 2, 4]), ('1', [1]*5),
                                ('2', [1, 2, 2, 2, 2]), ('4', [1, 2, 2, 4, 4])]:
            with patch.dict(os.environ, {capacity.SETTING: limit}):
                for cores, want in zip([1, 2, 3, 4, 8], expected):
                    with patch.object(capacity, 'cpu_capacity', return_value=cores):
                        self.assertEqual(capacity.worker_count(), want)

    def test_unsafe_configuration_falls_back_to_serial(self):
        with patch.dict(os.environ, {capacity.SETTING: '3'}), self.assertLogs(capacity.LOG):
            self.assertEqual(capacity.worker_count(), 1)
        with patch.dict(os.environ, {capacity.SETTING: '4'}), \
                patch.object(capacity, 'cpu_capacity', side_effect=PermissionError):
            self.assertEqual(capacity.worker_count(), 1)
