"""Package private Owner Review from immutable M0 images and paired R3 render inputs.

Run inside the QA vault. The downloadable gallery contains rendered actions only.
Private source publications, score fingerprints and raw action evidence stay local.
"""
import argparse
from collections import Counter
from hashlib import sha256
from html import escape
from io import BytesIO
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile, ZIP_DEFLATED

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PIL import Image
from taiko_bot.portfolio.presentation import project_bot, render_image

GROUPS = {'locked': '定向样本', 'unseen': '原独立玩家样本', 'later': '后续时间窗'}
MODULES = {'pb': 'PB', 'flag': 'FLAG', 'specialist': '专项', 'crown': '皇冠'}
COURSES = {1:'梅', 2:'竹', 3:'松', 4:'鬼', 5:'里'}
STYLE = ('body{font:16px/1.55 system-ui,sans-serif;color:#1b242b;max-width:1320px;'
         'margin:auto;padding:1rem}a{color:#164e76}img{width:100%;height:auto}'
         '.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1rem}'
         'figure{margin:0}section{margin:2.5rem 0}th,td{padding:.4rem .65rem;text-align:left;'
         'border-bottom:1px solid #ddd}table{border-collapse:collapse}ol{padding-left:1.5rem}'
         'details{margin:1rem 0}h1,h2,h3{line-height:1.25}nav{display:flex;gap:1rem;flex-wrap:wrap}'
         '@media(max-width:720px){.pair{grid-template-columns:1fr}body{padding:.6rem}}')


def read(p):
    return json.loads(p.read_bytes())


def image_size(raw):
    with Image.open(BytesIO(raw)) as im:
        im.load()
        assert im.format == 'PNG'
        return im.size


def png(rel, title):
    return f'<figure><figcaption>{escape(title)}</figcaption><a href="{rel}"><img loading="lazy" src="{rel}" alt="{escape(title)}"></a></figure>'


def item_list(actions, *, lines=None):
    if not actions:
        return '<p>本页无目标。</p>'
    items = []
    for i, a in enumerate(actions):
        detail = lines[i] if lines is not None else a['goal']
        chart = f"{a['title']} · {COURSES[a['course']]} {a['stars']}★"
        items.append(f"<li>{escape(MODULES[a['module']])} · {escape(chart)} · {escape(detail)}</li>")
    return '<ol>' + ''.join(items) + '</ol>'


def head(title):
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{escape(title)}</title><style>{STYLE}</style></head><body><h1>{escape(title)}</h1>')


def audit(args, old_zip, files):
    # Keep the actual image bytes AND the original ordered target wording.
    # The original gallery predates the separate PB repair. Retain that receipt too.
    raw = old_zip.read('unseen/R3-M3/成熟.png')
    historical = (args.original/'unseen/R3-M3/成熟.png').read_bytes()
    assert historical == raw
    files['audit/原画廊178.png'] = raw
    prior = old_zip.read('图卡对照.html').decode()
    match = re.search(r'<section><h2>独立玩家留出 · 成熟</h2>(.*?)</section>',prior,re.S)
    if not match:
        raise ValueError('178 original figure missing')
    detail = re.search(r'<details>.*?</details>',match.group(0),re.S).group(0)
    files['audit/原画廊逐项清单.html'] = (head('178 条成绩 · 原画廊逐项推荐清单') +
                                      detail + '</body></html>').encode()
    files['audit/PB复核时的旧投影.png'] = (args.pb/'R3-M3/成熟.png').read_bytes()
    old_rows = read(args.original/'unseen/R3-M3/成熟.json')['examples']
    revised = read(args.pb/'R3-M3/成熟.json')['examples']
    assert len([a for a in revised if a['module']=='pb' and a['target']==819800]) == 1
    contents = ("<h2>178 条成绩样本的旧页面</h2><p>原画廊保存于上次 PB 复核之前。"
                "两张旧图均由当时的渲染器生成。原始逐项清单可展开核对，专项的阶段可与当前图卡逐项比对。</p>"
                '<p><a href="audit/原画廊逐项清单.html">原画廊逐项清单原文</a></p><div class="pair">'
                + png('audit/原画廊178.png','原画廊 R3 错页') + png('audit/PB复核时的旧投影.png','PB 复核后的原图')
                + '</div><details><summary>两次历史回放的逐项目标</summary><div class="pair">'
                + '<div><h3>原画廊</h3>'+item_list(old_rows)+'</div><div><h3>PB 复核时</h3>'
                + item_list(revised)+'</div></div></details>')
    return contents


def build(args):
    files, stats, page, nav = {}, [], [], []
    with ZipFile(args.old_zip) as z:
        for group, label in GROUPS.items():
            for p in sorted((args.original/group/'R3-M0').glob('*.json')):
                case = p.stem
                base = read(p)
                cur = read(args.replayed/group/'R3-M3'/p.name)
                frozen = read(args.replayed/group/'render-inputs'/p.name)
                assert all(cur[k] == base[k] for k in ('catalog','fingerprint','decision','portrait'))
                m0_path, r3_path = (f'{group}/{arm}/{case}.png' for arm in ('R3-M0','R3-M3'))
                m0 = z.read(m0_path)
                assert m0 == p.with_suffix('.png').read_bytes()
                assert m0 == (args.gallery/m0_path).read_bytes()
                files[m0_path] = m0
                actions = frozen['displayActions']
                capacity = frozen['displayPolicy']
                assert capacity == cur['displayPolicy']
                projection = project_bot(frozen)
                cards = [card for section in projection.sections for card in section.cards]
                assert [card.action_id for card in cards] == [a['actionId'] for a in actions]
                assert len({a['family'] for a in actions}) == len(actions)
                assert all(len(section.cards)<=capacity['limit'] for section in projection.sections)
                assert [a['goal'] for a in actions] == [r['goal'] for r in cur['examples']]
                lines = [' · '.join(card.lines) for card in cards]
                for a,line in zip(actions,lines):
                    if a['module']=='specialist':
                        stage = a['evidence']['details'].get('fit',{}).get('stage')
                        if a['kind']=='explore_chart':
                            assert '基础探索' in line
                        elif stage:
                            assert stage in line, (a['title'],stage,line)
                files[r3_path] = render_image(projection, assets=args.assets)
                size = image_size(files[r3_path])
                a_count = cur['tiers'].get('A',0)
                assert cur['readyInA']*2 >= a_count
                identical = cur['firstFourStable']
                row = dict(group=group, case=case, records=cur['portrait']['rows'], valid=capacity['validCharts'],
                           independentFamilies=capacity['independentFamilies'], courses=capacity['courses'],
                           qualified=capacity['candidateFamilies'], limit=capacity['limit'], shown=cur['shown'],
                           aCount=a_count, readyInA=cur['readyInA'], firstFourStable=identical,
                           duplicates=len(actions)-len({a['family'] for a in actions}),
                           nextPageRepeatFamilies=cur['repeatFamilies'], size=size,
                           stages=dict(Counter(a['evidence']['details'].get('fit',{}).get('stage') or a['kind']
                                               for a in actions if a['module']=='specialist')),
                           m0SHA256=sha256(m0).hexdigest(), r3SHA256=sha256(files[r3_path]).hexdigest())
                stats.append(row)
                key=f'case-{len(stats)}'
                title=f'{label} · {case} · {row["records"]} 条成绩'
                nav.append(f'<a href="#{key}">{escape(label)} {escape(case)}</a>')
                n = ' / '.join(str(cur['shown'].get(m,0)) for m in MODULES)
                page.append(f'<section id="{key}"><h2>{escape(title)}</h2>'
                            f'<p>有效实绩 {row["valid"]} 谱 · {row["independentFamilies"]} 曲族 · '
                            f'每模块上限 {row["limit"]} · PB / FLAG / 专项 / 皇冠实际展示 {n}</p>'
                            '<div class="pair">'+png(m0_path,'0.40.1 · 历史原图')+png(r3_path,'R3 · 新图卡')+'</div>'
                            '<details><summary>逐项推荐清单</summary><div class="pair">'
                            '<div><h3>0.40.1</h3>'+item_list(base['examples'])+'</div>'
                            '<div><h3>R3</h3>'+item_list(actions,lines=lines)+'</div></div></details>'
                            '<p><a href="#cases">返回目录</a></p></section>')
        original_audit = audit(args,z,files)
    assert len(stats)==18 and len({(r['group'],r['case']) for r in stats})==18
    html = (head('太鼓达人组合推荐 · 图卡配对复核') +
            '<p>18 组相同玩家快照、成绩指纹、曲目目录与决策时间的离线配对。'
            '每组左图为原始 0.40.1 文件，右图及清单从同一组已选动作生成。</p>'
            '<h2 id="cases">样本目录</h2><nav>'+''.join(nav)+'<a href="#audit">178 条成绩旧页审计</a></nav>'
            +''.join(page)+'<section id="audit">'+original_audit+'</section></body></html>')
    files['图卡对照.html'] = html.encode()
    args.out.mkdir(mode=0o700,parents=True,exist_ok=True)
    for name, data in files.items():
        dst=args.out/name
        dst.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        dst.write_bytes(data)
        dst.chmod(0o600)
    target=args.out.with_suffix('.zip')
    with ZipFile(target,'w',ZIP_DEFLATED,compresslevel=5) as z:
        for name,data in files.items():
            z.writestr(name,data)
    target.chmod(0o600)
    with ZipFile(target) as z:
        assert not z.testzip()
        refs = re.findall(r'(?:href|src)="([^"]+)"',html)
        assert all(link.startswith('#') or link in z.namelist() for link in refs)
        assert all(z.read(name)==data for name,data in files.items())
    args.stats.write_text(json.dumps(stats,ensure_ascii=False,indent=2)+'\n')
    print('case count',len(stats),'archive bytes',target.stat().st_size,'SHA256',sha256(target.read_bytes()).hexdigest())


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('original','old-zip','gallery','pb','replayed','out','assets','stats'):
        p.add_argument('--'+key,type=Path,required=True)
    build(p.parse_args())
