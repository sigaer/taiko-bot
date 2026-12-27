"""The same published score drives the congratulation, costume and badge."""
import copy
from pathlib import Path
from unittest.mock import Mock

from PIL import Image
import pytest

from taiko_bot.runtime.player.center import native_wahlap_update as native
from taiko_bot.runtime.player.center.update_comparison import dan_promotion
from taiko_bot.runtime.player.promotion import image, plate


@pytest.mark.parametrize('mark,bg,ink', [
    (1,'W','w'), (2,'G','w'), (3,'R','w'), (4,'W','g'), (5,'G','g'), (6,'R','g'),
])
def test_screen_layers_for_every_grade(mark, bg, ink):
    first = [5,4,3,2,1,11,2,3,4,5,6,7,8,9,10,14,15,16,17]
    for grade, glyph in enumerate(first, 1):
        pair = 12 if grade <= 5 else 13 if grade <= 15 else 18
        assert image.layers(grade,mark) == (bg,[f'{ink}_{n:02}.png' for n in (glyph,pair,19,20)])


def _snapshot(marks):
    return dict(profile={'gameCostume': {'mydon_name':'测试', 'color_face':4}},
                dojo={'version':'2026','levelList':marks})


@pytest.mark.parametrize('before,after,expected', [
    (None, [0, '02'], (2,2)),
    ([1], [4,0,3], (3,3)),
    ([1,2], [1,6], (2,6)),
    ([1,2], [6,2], None),
    ([1,2], [1,2], None),
    ([1,2], [1,3], None),
    ([1,4], [1,6], None),
    ([], [-1,0], None),
])
def test_update_image_pair(monkeypatch, before, after, expected):
    render = Mock(return_value=b'celebration')
    monkeypatch.setattr(image,'render',render)
    current = _snapshot(after)
    previous = None if before is None else _snapshot(before)
    result = {'ok':True, 'danPromotion':dan_promotion(previous, current)}
    changes = Mock(return_value=b'changes')
    native._add_image(result, '12345', True, previous, current, changes)
    assert result['image']==b'changes'
    assert changes.call_args.kwargs['current_userdata'] is current
    if expected:
        assert render.call_args.args[:3]==(current['profile'],*expected)
        assert result['celebration']==b'celebration'
    else:
        render.assert_not_called()
        assert 'celebration' not in result


@pytest.mark.parametrize('fail', ['changes','celebration'])
def test_each_image_is_optional(monkeypatch, fail):
    current = _snapshot([])
    current['dojo']['scores'] = [{'dan_id':'07','highscore_dan_result':'05'}]
    result = {'ok':True, 'message':'更新成功！','danPromotion':dan_promotion(None, current)}
    render = Mock(return_value=b'celebration')
    changes = Mock(return_value=b'changes')
    (render if fail=='celebration' else changes).side_effect = FileNotFoundError()
    monkeypatch.setattr(image,'render',render)
    native._add_image(result,'12345',False,None,current,changes)
    assert result['ok'] and render.call_args.args[1:3]==(7,5)
    assert result['image']==(None if fail=='changes' else b'changes')
    assert result.get('celebration')==(None if fail=='celebration' else b'celebration')


def test_suit_replaces_equipment_only_for_render(monkeypatch):
    raw = dict(costume_1=88,costume_2=13,costume_3=29,costume_4=2,costume_5=10,got_dan_max=11,
               color_face='0',color_limb=10,color_body='008')
    original = copy.deepcopy(raw)
    render = Mock(return_value=Image.new('RGBA',(32,32),'red'))
    monkeypatch.setattr(image,'render_dress',render)
    image._draw_don(Image.new('RGBA',(1920,1080)), Path('assets'),raw,17)
    assert raw==original
    assert render.call_args.args[0]['profile']['gameCostume']==dict(
        costume_1=36,got_dan_max=17,color_face=0,color_limb=10,color_body=8)


def test_all_four_text_layers_use_pangwa(monkeypatch, tmp_path):
    calls=[]
    def stamp(stage,font,text,*args):
        calls.append((font.name,text))
    def png(path):
        if path.name=='name_plate_0.png':
            return Image.new("RGBA",(556,90))
        return Image.new("RGBA",(8,8))
    for module in (plate,image):
        monkeypatch.setattr(module,'png',png)
        monkeypatch.setattr(module,'stamp',stamp)
    monkeypatch.setattr(image,'_draw_don',Mock())
    profile={'gameCostume':dict(mydon_name='小咚♪',title='火树银花',titleplate_id='../invalid')}
    image.render(profile,7,1,tmp_path)
    assert calls==[('FZPW_GBK.ttf',s) for s in ('段位提升至“二段”','火树银花','小咚♪','玩家1')]


def test_mixed_font_runs_can_have_fractional_width(monkeypatch):
    monkeypatch.setattr(plate.ImageFont,'truetype',Mock(return_value=object()))
    monkeypatch.setattr(plate,'text_bbox',lambda *a:(0,1,164.5,58))
    draw = Mock()
    monkeypatch.setattr(plate,'draw_text',draw)
    plate.stamp(Image.new('RGBA',(200,30)), Path('fixture.ttf'),'小咚♪',(100,15),22,147,2)
    draw.assert_called_once()
