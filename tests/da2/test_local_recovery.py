from io import BytesIO
import json
import pytest


def test_read_scope():
    from da2.ops.read_worker import request
    spec = dict(run='r', pin='123', identity='12345', lifetime=30)
    def frame(**changes):
        return BytesIO(json.dumps(dict(spec, **changes)).encode()+b'\n')
    assert request(frame(), 'r', '123') == spec
    for invalid in [dict(lifetime=True), dict(lifetime=901), dict(identity='../'),
                    dict(pin='321'), dict(run='x'), dict(mode='write')]:
        with pytest.raises(ValueError):
            request(frame(**invalid), 'r', '123')


def test_wal_retention(tmp_path, monkeypatch):
    from da2.ops import local_backup as b
    root, spool = tmp_path / 'backup', tmp_path / 'wal'
    root.mkdir()
    spool.mkdir()
    monkeypatch.setattr(b, 'ROOT', root)
    monkeypatch.setattr(b, 'SPOOL', spool)
    first = '00000001000000000000000B'
    info = dict(cluster='id', first=first)
    old = '00000001000000000000000A'
    keep = [first, '00000001000000000000000C', '000000020000000000000001', '00000002.history', 'extra']
    for name in [old, *keep]:
        (spool / name).write_bytes(b'x')
    monkeypatch.setattr(b, 'stored', lambda _: None)
    with pytest.raises(RuntimeError):
        b.prune(None, info)
    assert (spool/old).is_file()
    monkeypatch.setattr(b, 'stored', lambda _: info)
    b.prune(None, info)
    assert set(p.name for p in spool.iterdir()) == set(keep)
