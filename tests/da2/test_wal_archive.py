import gzip
import subprocess

import pytest

from da2.ops.backup_workspace import prepare_workspace
from da2.ops.restore_probe import verify_segment
from maintenance.da2.production import wal


def test_archive_retries_compare_original_content_and_restore(tmp_path, monkeypatch):
    spool = tmp_path / 'spool'
    spool.mkdir()
    source = tmp_path / '00000001000000000000000A'
    source.write_bytes(b'x' * (1 << 24))
    target = spool / (source.name + '.gz')
    monkeypatch.setattr(wal, 'FLOOR', 0)
    monkeypatch.setattr(wal, 'LIMIT', 100000)
    wal.archive(source, target)
    verify_segment(target)
    data = target.read_bytes()
    assert len(data) < wal.LIMIT
    assert subprocess.check_output(['/usr/bin/gzip', '-dc', '--', target]) == source.read_bytes()
    monkeypatch.setattr(wal, 'LIMIT', 1)
    wal.archive(source, target)
    source.write_bytes(b'wrong')
    with pytest.raises(ValueError, match='collision'):
        wal.archive(source, target)
    assert target.read_bytes() == data
    with pytest.raises(RuntimeError, match='pressure'):
        wal.archive(source, spool / 'more.gz')
    assert list(spool.iterdir()) == [target]
    target.write_bytes(data[:-3])
    with pytest.raises(EOFError):
        verify_segment(target)
    target.write_bytes(gzip.compress(b'too short'))
    with pytest.raises(RuntimeError):
        verify_segment(target)


def test_failed_compression_does_not_leave_archive(tmp_path, monkeypatch):
    def fail(*args):
        raise OSError('interrupted')

    raw = tmp_path / 'wal'
    raw.write_bytes(b'keep')
    monkeypatch.setattr(wal, 'FLOOR', 0)
    monkeypatch.setattr(wal.shutil, 'copyfileobj', fail)
    with pytest.raises(OSError, match='interrupted'):
        wal.archive(raw, tmp_path / 'wal.gz')
    assert list(tmp_path.iterdir()) == [raw]


def test_failed_restore_retry_preserves_published_base(tmp_path):
    published = tmp_path / ('base-' + 'a' * 32)
    published.mkdir()
    (published / 'base.tar.gz').write_bytes(b'keep')
    work = prepare_workspace(tmp_path)
    (work / ('base-' + 'b' * 32)).mkdir()
    (work / 'pointer.tmp').touch()
    probe = work / 'verify-ab3cdefg' / 'db'
    probe.mkdir(parents=True)
    (probe / 'backup_manifest').touch()
    for entry in ('postmaster.pid', 'link'):
        guard = probe / entry
        if entry == 'link':
            guard.symlink_to(published)
        else:
            guard.touch()
        with pytest.raises(RuntimeError):
            prepare_workspace(tmp_path)
        assert len(list(work.iterdir())) == 3
        guard.unlink()
    assert not list(prepare_workspace(tmp_path).iterdir())
    assert (published / 'base.tar.gz').read_bytes() == b'keep'
