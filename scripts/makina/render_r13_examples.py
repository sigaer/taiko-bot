"""Six synthetic static display examples; no native user, QQ transport or ledger."""
import json, os, sys
from pathlib import Path
if not os.environ.get('QA_RUN_ID'):
    raise SystemExit('Run through the existing memory QA vault')
root = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(root), str(root/'tests/makina'), str(root/'packages/taiko-application/src')]
from PIL import Image, ImageDraw
from test_legacy_ui import LegacyPages, legacy_state
from taiko_bot.makina.presentation.image import available_font, render_text_image
font = available_font('/home/sigaer/taiko')
output = Path(os.environ['QA_EVIDENCE_DIR'])
examples = [
    ('01-new', (2,2,1,None,None), 'first_makina_observation'),
    ('02-casual', (45,30,20,3,None), 'first_makina_observation'),
    ('03-regular', (240,180,160,60,12), 'makina_first_publication'),
    ('04-veteran', (1200,700,850,350,90), 'makina_first_publication'),
    ('05-adopted', (500,320,250,100,30), 'r1_3_adoption'),
    ('06-unknown', (None,None,None,None,None), 'r1_3_adoption'),
]
sheet = Image.new('RGB', (1560, 1700), '#dfe9df')
metadata = []
for i, (name, values, kind) in enumerate(examples):
    data = legacy_state(values, kind=kind)
    if i == 5:
        data['legacy']['latest']['coverage'] = {key:'unavailable' for key in data['legacy']['latest']['metrics']}
    reply = LegacyPages().page('履历', data)
    png = render_text_image(reply, font)
    path = output/(name+'.png')
    path.write_bytes(png.getvalue())
    image = Image.open(png)
    metadata.append({'example':name, 'width':image.width, 'height':image.height, 'origin':kind})
    image.thumbnail((510, 830))
    x,y=(i%3)*520,(i//3)*850
    sheet.paste(image,(x,y))
    (output/(name+'.txt')).write_text(reply.text)
sheet.save(output/'six-legacy-examples.png')
for name, command in [('details','履历详情'),('milestones','履历成就'),('journey','共同成长')]:
    reply = LegacyPages().page(command, legacy_state())
    (output/(name+'.png')).write_bytes(render_text_image(reply, font).getvalue())
(output/'examples.json').write_text(json.dumps(metadata, indent=2))
print(json.dumps({'examples':len(examples),'output':str(output)},ensure_ascii=False))
