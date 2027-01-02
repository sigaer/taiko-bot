import hashlib
import pytest
from taiko_bot.offline.catalog_downloads import download_file, catalog_resource_root
from taiko_bot.offline.catalog_images import image_plan
from taiko_bot.offline.catalog_resources import single_levels


class Response:
    status_code=200
    def __init__(self,data): self.data=data
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def raise_for_status(self): pass
    def iter_content(self,size): yield self.data


class Session:
    def __init__(self,data): self.data=data;self.calls=0
    def get(self,*args,**kwargs): self.calls+=1;return Response(self.data)


def descriptor(data):
    sha=hashlib.sha256(data).hexdigest()
    return {'sha256':sha,'size':len(data),'url':'https://distrib.ourtaiko.org/database/'+sha+'.tja'}


def test_remote_resource_integrity_and_resumable_cache(tmp_path):
    data=b'TITLE:Test\n';session=Session(data);path=tmp_path/'test.tja'
    assert download_file(descriptor(data),path,maximum=100,session=session)==path
    assert path.read_bytes()==data and session.calls==1
    download_file(descriptor(data),path,maximum=100,session=session)
    assert session.calls==1
    with pytest.raises(ValueError,match='integrity'):
        download_file(descriptor(data),tmp_path/'bad.tja',maximum=100,session=Session(b'x'*len(data)))
    assert not (tmp_path/'bad.tja').exists() and not list(tmp_path.glob('.download-*'))


def test_remote_manifest_rejects_untrusted_hosts_and_oversized_objects(tmp_path):
    source=descriptor(b'abc');source['url']=source['url'].replace('distrib.ourtaiko.org','example.invalid')
    with pytest.raises(ValueError,match='manifest'):download_file(source,tmp_path/'x',maximum=10,session=Session(b'abc'))
    with pytest.raises(ValueError,match='manifest'):download_file(descriptor(b'abc'),tmp_path/'x',maximum=2,session=Session(b'abc'))


def test_image_plan_excludes_double_sides_and_keeps_single(tmp_path):
    ese=tmp_path/'ese';ese.mkdir()
    source=tmp_path/'assets/catalog_sources/ourtaiko/a/chart.tja'
    source.parent.mkdir(parents=True);source.write_text('test')
    song={'id':7,'resource_source':'ourtaiko','tja_path':'a/chart.tja','song_name':'Test','level_4':8,
          'ourtaiko_difficulties':[{'difficulty':4,'side':'p1','level':8},{'difficulty':4,'side':'p2','level':8}]}
    plan=image_plan([song],root=tmp_path,ese_root=ese)
    assert len(plan['jobs'])==1 and plan['jobs'][0]['side']=='single'
    assert plan['jobs'][0]['tja']==str(source)
    song['song_name']='【双打】 Test'
    assert not image_plan([song],root=tmp_path,ese_root=ese)['jobs']


def test_resource_manifest_accepts_verified_sakura_cdn(tmp_path):
    data=b'TITLE:Test\n';source=descriptor(data)
    source['url']=source['url'].replace('distrib.ourtaiko.org/database','static.sakura-bot.cn/ourtaiko/database')
    assert download_file(source,tmp_path/'chart.tja',maximum=100,session=Session(data)).read_bytes()==data
    source['url']=source['url'].replace('/ourtaiko/database/', '/other/')
    with pytest.raises(ValueError,match='manifest'):
        download_file(source,tmp_path/'other.tja',maximum=100,session=Session(data))


def test_single_course_after_double_does_not_inherit_style():
    text='COURSE:Oni\nLEVEL:8\nSTYLE:Double\n#START P1\n1111,\n#END\nCOURSE:Hard\nLEVEL:5\n#START\n1111,\n#END\n'
    assert single_levels(text)=={3:5}


def test_failed_image_archive_keeps_retry_marker(tmp_path, monkeypatch):
    from taiko_bot.offline import catalog_images
    marker=tmp_path/catalog_images.ARCHIVE_MARKER
    assert catalog_images.publish_image_archives(root=tmp_path) is False
    marker.parent.mkdir(parents=True);marker.write_text('{"pending":true}')

    class Process:
        pid=123
        returncode=1
        def communicate(self,timeout): return '', 'failed archive'

    monkeypatch.setattr(catalog_images.subprocess,'Popen',lambda *a,**k:Process())
    monkeypatch.setattr(catalog_images.os,'killpg',lambda *a:None)
    with pytest.raises(RuntimeError,match='archives failed'):
        catalog_images.publish_image_archives(root=tmp_path)
    assert marker.is_file()
    Process.returncode=0
    assert catalog_images.publish_image_archives(root=tmp_path) is True
    assert not marker.exists()


def test_optional_static_mirror_failure_does_not_block_catalog(monkeypatch, tmp_path):
    import subprocess
    from taiko_bot.offline import catalog_publication
    def failed(*args,**kwargs):
        assert kwargs['timeout']==30
        raise subprocess.CalledProcessError(1,['ossutil'])
    monkeypatch.setattr(catalog_publication.subprocess,'run',failed)
    assert catalog_publication.sync_public_mirror(tmp_path/'song_data.json','oss://synthetic/song_data.json') is False


def test_missing_note_counts_fill_maintained_songs_without_overwriting_values():
    from taiko_bot.offline.catalog_constants import fill_missing_note_counts
    song={'id':1500,'level_3':7,'level_4':9,'level_5':'-','max_combo':['-','-','-',728,'-']}
    charts=[{'course':'hard_single','branch':'unbranched','totalNotes':462},
            {'course':'oni','branch':'unbranched','totalNotes':999},
            {'course':'edit','branch':'master','totalNotes':1000},
            {'course':'normal_p1','branch':'unbranched','totalNotes':123}]
    fill_missing_note_counts(song,charts,{3:7,4:9,5:10})
    assert song['max_combo']==['-','-',462,728,'-']


def test_published_sources_are_read_only_even_through_a_staging_link(tmp_path, monkeypatch):
    from taiko_bot.offline import catalog_downloads as downloads
    live = tmp_path / 'published'
    live.mkdir()
    monkeypatch.setattr(downloads, 'CHARTS', live)
    assert downloads.resource_root('/home/sigaer/taiko') == live / 'ourtaiko'
    linked = tmp_path / 'linked'
    linked.symlink_to(live)
    session = Session(b'abc')
    with pytest.raises(ValueError, match='isolated'):
        download_file(descriptor(b'abc'), linked/'new.tja', maximum=4, session=session)
    assert not session.calls and not list(live.iterdir())


@pytest.mark.parametrize('mirror_works', [True, False])
def test_chart_resources_come_from_the_nearest_root_else_the_canonical_one(tmp_path, monkeypatch, mirror_works):
    import requests
    from taiko_bot.offline import catalog_downloads as downloads
    tja = b'TITLE:Test\nWAVE:song.ogg\nCOURSE:Oni\nLEVEL:8\n#START\n1111,\n#END\n'
    source, api = 'a' * 32, 'https://net.ourtaiko.org/api/v2'
    mirror, canonical = 'https://static.sakura-bot.cn/ourtaiko/', 'https://distrib.ourtaiko.org/'
    resources, files = {}, {}
    for kind, data, extension in (('tja', tja, '.tja'), ('audio', b'sound', '.ogg')):
        digest = hashlib.sha256(data).hexdigest()
        resources[kind] = {'path': 'database/' + digest + extension, 'sha256': digest, 'size': len(data)}
        files[resources[kind]['path']] = data
    answers = {
        f'{api}/sources/official/charts/{source}/resources': {'chartId': source, 'resources': resources},
        f'{api}/distribution/source': {'mirror': True, 'baseUrl': mirror, 'canonicalBaseUrl': canonical},
    }
    fetched = []

    class Site:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def get(self, url, **kwargs):
            if url in answers:
                response = Response(b'')
                response.json = lambda: answers[url]
                return response
            fetched.append(url)
            if url.startswith(mirror) and not mirror_works:
                raise requests.ConnectionError
            return Response(files[url.removeprefix(mirror).removeprefix(canonical)])

    monkeypatch.setattr(downloads.requests, 'Session', Site)
    chart = {'id': source, 'hasFiles': True, 'difficulties': [{'course': 'Oni', 'side': 'single', 'level': 8}]}
    result = downloads.download_chart_resources(chart, tmp_path)
    root = downloads.resource_root(tmp_path)
    assert (root / result['tja_path']).read_bytes() == tja
    assert (root / result['audio_path']).read_bytes() == b'sound'
    roots = [mirror] if mirror_works else [mirror, canonical]
    assert fetched == [r + resources[kind]['path'] for kind in ('tja', 'audio') for r in roots]
