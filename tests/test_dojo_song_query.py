"""Dan references use authoritative course order instead of fuzzy alias ties."""
import importlib
import json
from pathlib import Path
import sys
from types import ModuleType

import pytest


@pytest.fixture
def host(tmp_path, monkeypatch):
    import taiko_bot
    name = '_dojo_query_test_host'
    package = ModuleType(name)
    package.__path__ = [str(Path(taiko_bot.__file__).parent / 'runtime/public')]
    config = ModuleType(name + '.config')
    config.root = lambda: tmp_path
    config.profile = lambda: 'center'
    monkeypatch.setitem(sys.modules, name, package)
    monkeypatch.setitem(sys.modules, name + '.config', config)
    provider = importlib.import_module(name + '.provider')
    parser = importlib.import_module(name + '.dojo_query').parse_dojo_song_reference
    directory = tmp_path / 'songs'
    directory.mkdir()
    def write(filename, payload):
        (directory / filename).write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
    write('song_data.json', [dict(id=833, song_name_jp='Goldfish City'),
                            dict(id=1041, song_name_jp='Bachimuchi')])
    write('song_alias.json', [dict(id=833, aliases=['虹21名人二', '21名人3']),
                             dict(id=1041, aliases=['虹21名人三'])])
    grade = dict(grade='名人', songs=[dict(id=833), dict(id=833), dict(id=1041)])
    write('grade_dojo_nijiiro_history_simple.json',
          dict(versions={str(year): dict(grades=[grade]) for year in range(2020, 2025)}))
    for year in (2025, 2026):
        write(f'grade_dojo_nijiiro_{year}_simple.json', dict(grades=[grade]))
    yield provider, parser, config, write
    for key in tuple(sys.modules):
        if key.startswith(name + '.'):
            sys.modules.pop(key, None)


@pytest.mark.parametrize('year', range(20, 27))
@pytest.mark.parametrize('prefix', ['', '虹', '20', '虹20'])
@pytest.mark.parametrize('order', ['3', '三'])
def test_reference_variants(host, year, prefix, order):
    provider, _, _, _ = host
    assert provider.query_with_mode(f'{prefix}{year}名人{order}') == ([[1041, 'Bachimuchi']], 'exact_id')


@pytest.mark.parametrize('grade,expected', [
    ('五级', '五級'), ('五級', '五級'), ('初段', '初段'), ('二段', '二段'),
    ('三段', '三段'), ('四段', '四段'), ('五段', '五段'), ('六段', '六段'),
    ('七段', '七段'), ('八段', '八段'), ('九段', '九段'), ('十段', '十段'),
    ('玄人', '玄人'), ('名人', '名人'), ('超人', '超人'), ('达人', '達人'),
    ('達人', '達人'), ('1段', '初段'), ('10段', '十段'), ('3级', '三級'),
])
@pytest.mark.parametrize('order,position', [('1', 1), ('一', 1), ('2', 2), ('二', 2), ('3', 3), ('三', 3)])
def test_grade_and_position_variants(host, grade, expected, order, position):
    assert host[1](f'虹2026{grade}{order}') == ('2026', expected, position)


@pytest.mark.parametrize('text', ['', None, 'Bachi! Muchi!?', '2026', '21名人', '21名人4', '21名人三abc', '121名人3', '2027名人3'])
def test_only_complete_references_are_intercepted(host, text):
    assert host[1](text) is None


def test_width_spaces_and_traditional_grade(host):
    assert host[1](' 虹２０２２ 達人 ２ ') == ('2022', '達人', 2)


@pytest.mark.parametrize('profile', ['center', 'client'])
def test_provider_uses_course_order_even_without_fuzzy(host, profile):
    provider, _, config, _ = host
    config.profile = lambda: profile
    assert provider.query_with_mode('21名人3', allow_fuzzy=False, allow_partial=False) == ([[1041, 'Bachimuchi']], 'exact_id')


@pytest.mark.parametrize('songs', [[], [dict(id=-1)], [dict(id=999999)], [dict(id=833, unavailable=True)]])
def test_missing_course_song_never_falls_back_to_alias(host, songs):
    provider, _, _, write = host
    write('grade_dojo_nijiiro_2026_simple.json', dict(grades=[dict(grade='名人', songs=songs)]))
    assert provider.query_with_mode('26名人1') == ([], None)
    assert provider.query_with_mode('26超人1') == ([], None)


def test_course_correction_is_visible_on_next_query(host):
    provider, _, _, write = host
    assert provider.query_with_mode('26名人3')[0][0][0] == 1041
    write('grade_dojo_nijiiro_2026_simple.json', dict(grades=[dict(grade='名人', songs=[dict(id=833)] * 3)]))
    assert provider.query_with_mode('26名人3')[0][0][0] == 833


def test_client_hidden_song_is_not_returned(host):
    provider, _, config, write = host
    config.profile = lambda: 'client'
    write('song_data.json', [dict(id=987, song_name_jp='Hidden')])
    write('grade_dojo_nijiiro_2026_simple.json', dict(grades=[dict(grade='名人', songs=[dict(id=987)])]))
    assert provider.query_with_mode('26名人1') == ([], None)
