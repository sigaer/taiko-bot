import asyncio
import hashlib
import json
from pathlib import Path

import httpx
import pytest
from jsonschema import Draft202012Validator

from taiko_bot.readonly.envelope import json_bytes
from taiko_bot.readonly.resolve import Resolver
from taiko_bot.readonly.service import Application, ROUTE


ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / 'docs/readonly/resolve-chart.schema.json').read_text())
Draft202012Validator.check_schema(SCHEMA)
OUTPUT = Draft202012Validator({'$defs': SCHEMA['$defs'], '$ref': '#/$defs/resolve_chart_output'})
GROUP = 'A' * 32
AUTH = {'Authorization': 'Bearer fixture-service-only', 'x-taiko-venue': 'qqbot/group', 'x-taiko-group': GROUP}
CHART = b'TITLE:Alpha Beat\nCOURSE:3\nLEVEL:8\n#START\n1111,\n#END\nCOURSE:Ura\nLEVEL:9\n#START\n2222,\n#END\n'


def publish(root, name, data):
    path = root / name
    new = path.with_suffix('.next')
    new.write_bytes(json_bytes(data))
    new.replace(path)


@pytest.fixture
def setup(tmp_path):
    songs, ese, local = (tmp_path / d for d in ('songs', 'ese', 'ourtaiko'))
    for directory in (songs, ese, local):
        directory.mkdir()
    rows = [dict(id=11, song_name_jp='Alpha Beat', level_4=8, level_5=9, shelf_status=0,
                 version=['NAC', 'NS2'], tja_path='a.tja', resource_metadata={'tja_version': 'NAC'}),
            dict(id=12, song_name_jp='Alpha Beats', level_4=8, regions=['JP'], version=['AC8']),
            dict(id=13, song_name_jp='Weird', level_3=5, shelf_status=0, version=['NAC'])]
    publish(songs, 'song_data.json', rows)
    publish(songs, 'song_alias.json', [{'id': 11, 'aliases': ['星拍']}])
    publish(songs, 'song_id2tjapath.json', {'11': 'a.tja'})
    (ese / 'a.tja').write_bytes(CHART)
    app = Application(Resolver(songs, ese, local), 'fixture-service-only', [GROUP])
    return app, songs, ese, rows


def call(app, body, *, auth=AUTH, path=ROUTE, method='POST', raw=None, status=200):
    async def request():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            return await client.request(method, path, headers={**auth, 'content-type': 'application/json'},
                                        content=raw if raw is not None else json_bytes(body))
    response = asyncio.run(request())
    result = response.json()
    OUTPUT.validate(result)
    assert response.status_code == status, result.get('error')
    if status == 200:
        Draft202012Validator(SCHEMA).validate(dict(tool='resolve_chart', input=body, output=result))
        assert result['dataSha256'] == hashlib.sha256(json_bytes(result['data'])).hexdigest()
    return result


def args(**values):
    return {'region': 'UNKNOWN', 'gameVersion': None, **values}


@pytest.mark.parametrize('identifier,reason', [
    ({'query': 'Alpha Beat'}, 'exact_name'), ({'query': '星拍'}, 'exact_alias'), ({'songId': 11}, 'exact_id')])
def test_exact(setup, identifier, reason):
    app, songs, ese, _ = setup
    result = call(app, args(**identifier, course='Oni'))
    data = result['data']
    assert data['resolution'] == 'EXACT'
    candidate, = data['candidates']
    assert (candidate['songId'], candidate['course'], candidate['blockStartLine']) == (11, 'Oni', 4)
    assert candidate['sourceSha256'] == hashlib.sha256(CHART).hexdigest()
    assert reason in candidate['identityReason']
    hashes = {p['id']: p['sha256'] for p in result['provenance']}
    assert hashes['song_data.json'] == hashlib.sha256((songs/'song_data.json').read_bytes()).hexdigest()
    assert len({hashes['song_data.json'], hashes['catalog-snapshot'], hashes['tja/11'], result['dataSha256']}) == 4


def test_courses_duplicates_and_truncation(setup):
    app, songs, _, rows = setup
    rows.append(dict(id=14, song_name_jp='Alpha Beat', level_3=6, shelf_status=0))
    publish(songs, 'song_data.json', rows)
    data = call(app, args(query='Alpha Beat'))['data']
    assert data['resolution'] == 'AMBIGUOUS'
    assert [(c['songId'], c['course'], c['blockStartLine']) for c in data['candidates']] == [
        (11, 'Oni', 4), (11, 'Edit', 9), (14, 'Hard', None)]
    result = call(app, args(query='Alpha Beat', maxCandidates=1))
    assert result['data']['resolution'] == 'AMBIGUOUS'
    assert len(result['data']['candidates']) == 1
    assert 'CANDIDATES_TRUNCATED' in result['coverage']['omissions']


def test_fuzzy_multiple_and_no_matches(setup):
    app = setup[0]
    matches = call(app, args(query='Alphx Beat', course='Oni'))['data']
    assert matches['resolution'] == 'AMBIGUOUS'
    assert {c['songId'] for c in matches['candidates']} == {11, 12}
    assert all('fuzzy score=' in c['identityReason'] for c in matches['candidates'])
    for ident in ({'query': 'zzzzzzzzzzzzz'}, {'songId': 12345}):
        data = call(app, args(**ident))['data']
        assert data['resolution'] == 'UNMATCHED' and not data['candidates']


@pytest.mark.parametrize('sid,region,version,expected', [
    (11, 'CN', 'NAC', 'EXACT'), (11, 'CN', 'NS2', 'AMBIGUOUS'), (11, 'CN', 'AC8', 'UNMATCHED'),
    (11, 'JP', None, 'EXACT'), (12, 'JP', 'AC8', 'AMBIGUOUS'), (12, 'CN', None, 'AMBIGUOUS')])
def test_scope(setup, sid, region, version, expected):
    result = call(setup[0], args(songId=sid, region=region, gameVersion=version, course='Oni'))
    assert result['data']['resolution'] == expected
    if version == 'NS2':
        assert result['data']['candidates'][0]['gameVersion'] is None
    if sid == 11 and region == 'JP':
        assert result['status'] == 'PARTIAL'


@pytest.mark.parametrize('problem', ['missing', 'hash', 'symlink', 'escape', 'title', 'level', 'unterminated', 'empty', 'branch'])
def test_no_false_exact(setup, problem):
    app, songs, ese, rows = setup
    path = ese / 'a.tja'
    if problem == 'missing':
        path.unlink()
    elif problem == 'hash':
        rows[0]['tja_sha256'] = '0' * 64
        publish(songs, 'song_data.json', rows)
    elif problem == 'symlink':
        path.rename(ese.parent / 'unregistered')
        path.symlink_to(ese.parent / 'unregistered')
    elif problem == 'escape':
        publish(songs, 'song_id2tjapath.json', {'11': '../outside.tja'})
        assert call(app, args(songId=11), status=503)['error']['code'] == 'SOURCE_UNAVAILABLE'
        return
    else:
        changes = {'title': (b'Alpha Beat', b'Other'), 'level': (b'LEVEL:8', b'LEVEL:7'),
                   'empty': (b'1111,', b''), 'unterminated': (b'#END', b''),
                   'branch': (b'1111,', b'#BRANCHSTART p,50,80\n#N\n1111,\n#BRANCHEND')}
        path.write_bytes(CHART.replace(*changes[problem]))
    data = call(app, args(songId=11, course='Oni'))['data']
    assert data['resolution'] == 'AMBIGUOUS'
    assert data['candidates'][0]['identityStatus'] == 'POSSIBLE'


def test_snapshot_and_stale(setup):
    app, songs, _, rows = setup
    def read(**kw):
        return call(app, args(songId=11, course='Oni'), **kw)
    first = read()
    rows[0]['bpm'] = '123'
    publish(songs, 'song_data.json', rows)
    second = read()
    def revision(result):
        return next(p['sha256'] for p in result['provenance'] if p['id'] == 'catalog-snapshot')
    assert revision(first) != revision(second)
    publish(songs, 'song_id2tjapath.json', {})
    changed = read()
    assert revision(changed) != revision(second) and changed['data']['resolution'] == 'AMBIGUOUS'
    (songs/'song_alias.json').write_bytes(b'{')
    stale = read(status=503)
    assert stale['freshness']['state'] == 'STALE' and stale['data'] is None
    publish(songs, 'song_alias.json', [])
    assert read()['freshness']['state'] == 'CURRENT'


@pytest.mark.parametrize('body', [
    {}, args(), args(songId=True), args(query='  '), args(songId=1, query='A'), args(path='/tmp/foo', songId=2),
    args(query='x', url='http://invalid'), args(songId=1, command='id'), args(songId=1, maxCandidates=21),
    args(songId=1, course='Ultra'), args(songId=1, region='US'), args(songId=1, gameVersion=42)])
def test_invalid(setup, body):
    assert call(setup[0], body, status=400)['error']['code'] == 'INVALID_ARGUMENT'


def test_transport(setup):
    app = setup[0]
    for auth in ({}, {'Authorization': 'Bearer incorrect'}):
        assert call(app, {}, auth=auth, status=401)['error']['code'] == 'UNAUTHORIZED'
    call(app, {}, path='/internal/v1/taiko-readonly/tools/parse_chart', status=404)
    call(app, {}, method='PUT', status=400)
    call(app, {}, raw=b'x'*4097, status=413)
    call(app, {}, raw=b'{"songId":1,"songId":2}', status=400)
    with pytest.raises(ValueError):
        Application(app.resolver, '')


def test_sides_and_repeated_blocks(setup):
    app, _, ese, _ = setup
    (ese/'a.tja').write_bytes(CHART + b'COURSE:Oni\nSTYLE:Double\nLEVEL:8\n#START P1\n1,\n#END\n#START P2\n2,\n#END\n')
    data = call(app, args(songId=11, course='Oni'))['data']
    assert data['resolution'] == 'AMBIGUOUS'
    assert [c['side'] for c in data['candidates']] == ['SINGLE', 'P1', 'P2']
    assert len({c['chartId'] for c in data['candidates']}) == 3


def test_torn_catalog_is_rejected(setup, monkeypatch):
    from taiko_bot.readonly import resolve
    app, songs, _, rows = setup
    original = resolve.source_blocks
    def changed(*args):
        blocks = original(*args)
        publish(songs, 'song_data.json', rows)
        return blocks
    monkeypatch.setattr(resolve, 'source_blocks', changed)
    assert call(app, args(songId=11), status=503)['data'] is None


@pytest.mark.parametrize('query', ['/etc/shadow', '../outside', 'https://example.invalid/', '$(id)', 'sh -c whoami'])
def test_non_search_inputs(setup, query):
    call(setup[0], args(query=query), status=400)


def test_import_and_query_without_business_io(setup, tmp_path):
    import os
    import subprocess
    import sys

    _, songs, ese, _ = setup
    # A fixture sentry represents private state. Any access, including opening
    # for reading or connecting to a provider, fails the subprocess.
    private = tmp_path / 'private'
    private.mkdir()
    for name in ('players.sqlite', 'Publication', 'token', '.env'):
        (private / name).write_bytes(b'fixture')
    def fingerprint():
        return {p.relative_to(tmp_path): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).digest())
                for p in tmp_path.rglob('*') if p.is_file()}
    before = fingerprint()
    guard = """
import os, sys
from pathlib import Path
root = Path(sys.argv[1])
violations = []
def reject(event):
    violations.append(event)
    raise AssertionError(event)
def guard(event, args):
    if event == 'open':
        path, _, flags = args
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            reject('write-open')
        if isinstance(path, str) and ('/private/' in path or path.endswith(('.sqlite', '.lock', '.env'))
                                      or '/home/sigaer/taiko/' in path):
            reject('private-open')
    if event in ('os.mkdir', 'os.rename', 'os.remove', 'os.rmdir', 'os.chmod', 'os.link', 'os.symlink',
                 'os.system', 'subprocess.Popen', 'sqlite3.connect', 'socket.connect', 'socket.bind'):
        reject(event)
sys.addaudithook(guard)
from taiko_bot.readonly.service import Application, Resolver
r = Resolver(root/'songs', root/'ese', root/'ourtaiko')
for query in ({'songId': 11}, {'query':'星拍'}, {'query':'Alphx Beat'}):
    result = r.resolve(dict(query, region='UNKNOWN', gameVersion=None, course='Oni'))
    assert result['data']['candidates']
assert not violations
assert not any(k.startswith(('nonebot', 'taiko_store', 'feature_handler', 'taiko_bot.private_read_client',
                             'taiko_bot.runtime.public', 'taiko_bot.services.public_api')) for k in sys.modules)
"""
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT), *sys.path]), PYTHONDONTWRITEBYTECODE='1')
    subprocess.run([sys.executable, '-B', '-c', guard, str(tmp_path)], env=env, cwd=tmp_path, check=True)
    assert fingerprint() == before


def test_symlink_cannot_reuse_warm_catalog(setup):
    app, songs, _, _ = setup
    query = args(songId=11, course='Oni')
    original = call(app, query)
    repeat = call(app, query)
    assert original['requestId'] != repeat['requestId']
    assert original['dataSha256'] == repeat['dataSha256']
    path = songs / 'song_data.json'
    target = songs.parent / 'outside.json'
    path.rename(target)
    path.symlink_to(target)
    assert call(app, query, status=503)['freshness']['state'] == 'STALE'


def test_group_gate_and_no_extra_authority(setup):
    app = setup[0]
    for extra in ({}, {'x-taiko-venue': 'qqbot/direct', 'x-taiko-group': GROUP},
                  {'x-taiko-venue': 'qqbot/group', 'x-taiko-group': 'B'*32}):
        call(app, args(songId=11), auth={'authorization': AUTH['Authorization'], **extra}, status=403)
    call(app, args(songId=11, senderIsOwner=True), status=400)


def test_physical_index_independent_identity_and_freshness(setup):
    app, _, ese, _ = setup
    second = ese.parent/'ourtaiko'
    for parent in (ese, second):
        (parent/'.hidden').mkdir()
        (parent/'.hidden'/'unknown.TJA').write_bytes(CHART.replace(b'Alpha Beat', b'Unmapped'))
    result = call(app, args(query='Unmapped', course='Oni', region='JP'))
    left, right = result['data']['candidates']
    assert left['songId'] is right['songId'] is left['gameVersion'] is None
    assert left['region'] == right['region'] == 'UNKNOWN'
    assert left['sourceSha256'] == right['sourceSha256'] and left['fileId'] != right['fileId']
    assert all(c['fileSize'] > 0 and c['blockStartLine'] == 4 for c in (left,right))
    fid = left['fileId']
    found = call(app, args(fileId=fid, course='Oni'))['data']['candidates']
    assert [c['fileId'] for c in found] == [fid]
    old = ese/'.hidden'/'unknown.TJA'
    old.write_bytes(old.read_bytes().replace(b'1111,', b'2000,'))
    stale = call(app, args(fileId=fid))
    assert stale['data']['candidates'] == [] and 'STALE_FILE_ID' in stale['coverage']['omissions']
    assert call(app, args(fileId=right['fileId']))['data']['candidates']
    assert call(app, args(query='unknown'))['data']['candidates']


def test_unsupported_and_outside_link(setup):
    app, _, ese, _ = setup
    (ese/'odd.tja').write_bytes(b'TITLE:Odd\n#INCLUDE a.tja\n')
    outside = ese.parent/'private.tja'
    outside.write_bytes(CHART.replace(b'Alpha Beat', b'PrivateOnly'))
    (ese/'alien.tja').symlink_to(outside)
    (ese/'linked-dir').symlink_to(ese.parent, target_is_directory=True)
    (ese/'other.txt').write_bytes(outside.read_bytes())
    result = call(app, args(query='Odd'))
    item, = result['data']['candidates']
    assert item['course'] is None and item['sourceSha256'] and 'UNSUPPORTED_TJA' in result['coverage']['omissions']
    assert call(app, args(query='PrivateOnly'))['data']['candidates'] == []
    call(app, args(fileId='../private.tja'), status=400)


def test_pagination_across_identical_file_titles(setup):
    app, _, ese, _ = setup
    for i in range(3):
        (ese/f'dup{i}.tja').write_bytes(CHART.replace(b'Alpha Beat', b'Duplicate'))
    pages = [call(app, args(query='Duplicate', course='Oni', offset=i, maxCandidates=1))['data']
             for i in range(3)]
    assert [page['nextOffset'] for page in pages] == [1, 2, None]
    assert len({page['candidates'][0]['fileId'] for page in pages}) == 3


def test_catalog_digest_cannot_attach_old_song_to_new_file(setup):
    app, songs, ese, rows = setup
    rows[0]['tja_sha256'] = hashlib.sha256(CHART).hexdigest()
    publish(songs, 'song_data.json', rows)
    first = call(app, args(songId=11, course='Oni'))['data']['candidates'][0]
    (ese/'a.tja').write_bytes(CHART.replace(b'1111,', b'1112,'))
    stale = call(app, args(fileId=first['fileId']))
    assert not stale['data']['candidates']
    by_song = call(app, args(songId=11, course='Oni'))
    assert 'SOURCE_HASH_MISMATCH' in by_song['coverage']['omissions']
    assert all(c['sourceSha256'] is None and c['fileId'] is None for c in by_song['data']['candidates'])
    by_name = call(app, args(query='Alpha Beat', course='Oni'))
    physical, = [c for c in by_name['data']['candidates'] if c['fileId']]
    assert physical['songId'] is None and physical['fileId'] != first['fileId']
