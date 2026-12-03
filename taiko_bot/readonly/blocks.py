"""Identify closed #START blocks. No chart timing, scoring or note analysis."""
from dataclasses import dataclass

from sakura_taiko_core.parser.chart_analysis import normalize_course_name
from taiko_application.query.song_matching import normalize_song_query

from .files import digest, read_registered


# Recognised syntax for *block identification*. Timing and pattern semantics
# belong to the full Taiko Agent parser, not this scanner.
BLOCK_COMMANDS = frozenset("""
    #START #END #GOGOSTART #GOGOEND #SCROLL #MEASURE #BPMCHANGE #BARLINEOFF
    #BARLINEON #BRANCHSTART #BRANCHEND #N #E #M #SECTION #LYRIC #LEVELHOLD #DELAY
""".split())


@dataclass(frozen=True)
class Block:
    course: str
    side: str
    line: int
    level: str
    branch: str


def inspect_blocks(raw, titles):
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = raw.decode('cp932')
    if '\x00' in text:
        raise ValueError('binary source')
    names = set()
    blocks = []
    course, level, style = '', '', 'single'
    active = None
    for number, line in enumerate(text.splitlines(), 1):
        line = line.partition('//')[0].strip()
        key, sep, value = line.partition(':')
        key, value = key.strip().upper(), value.strip()
        cmd = line.upper().split()
        if cmd and cmd[0] in ('#IF', '#ELSE', '#ENDIF', '#INCLUDE'):
            raise ValueError('conditional source')
        if cmd and cmd[0].startswith('#') and cmd[0] not in BLOCK_COMMANDS:
            raise ValueError(f'unsupported directive {cmd[0][:48]}')
        if cmd[:1] == ['#START']:
            if active or not course or cmd[1:] not in ([], ['P1'], ['P2']):
                raise ValueError('unsupported start')
            side = cmd[1] if len(cmd) == 2 else 'SINGLE'
            if side == 'SINGLE' and style not in ('single', '1'):
                raise ValueError('unknown side')
            active = (course, side, number, level)
            branched = False
            has_measure = False
        elif cmd == ['#END']:
            if not active or not has_measure:
                raise ValueError('empty or unpaired block')
            blocks.append(Block(*active, 'UNKNOWN' if branched else 'UNBRANCHED'))
            active = None
        elif active:
            if key in {'COURSE', 'STYLE', 'LEVEL'} and sep:
                raise ValueError('unterminated block')
            if line.endswith(',') and not line.startswith('#'):
                has_measure = True
            if cmd[:1] == ['#BRANCHSTART']:
                branched = True
        elif sep:
            if key in {'TITLE', 'TITLEJA', 'TITLEZH', 'TITLEEN', 'TITLEZH_CN', 'TITLEZH_TW'}:
                if blocks:
                    raise ValueError('multiple title sections')
                names.add(normalize_song_query(value))
            elif key == 'COURSE':
                course, level, style = normalize_course_name(value), '', 'single'
            elif key == 'STYLE':
                style = value.lower()
            elif key == 'LEVEL':
                level = value
    if active or not names.intersection(normalize_song_query(t) for t in titles if t):
        raise ValueError('unverified source')
    return blocks


def source_blocks(row, mapping, ese_root, ourtaiko_root):
    sid = int(row['id'])
    path = (row.get('tja_path') or '').replace('\\', '/')
    expected = row.get('tja_sha256')
    source = row.get('resource_source') or 'ese'
    if source == 'ourtaiko':
        # The locally published OurTaiko asset is registered by song row and digest.
        # Its path lives in a separate namespace from the ESE id-to-path catalog.
        if not expected:
            return [], None, 'OURTAIKO_DIGEST_MISSING'
        root = ourtaiko_root
    elif source == 'ese' and path and mapping.get(sid) == path:
        root = ese_root
    else:
        return [], None, 'MAPPING_UNVERIFIED'
    if not path.lower().endswith('.tja'):
        return [], None, 'MAPPING_UNVERIFIED'
    try:
        raw = read_registered(root, path, 2 << 20)
        actual = digest(raw)
        if expected and actual != expected:
            return [], None, 'SOURCE_HASH_MISMATCH'
        blocks = inspect_blocks(raw, (row.get('song_name'), row.get('song_name_jp')))
    except (OSError, ValueError):
        return [], None, 'SOURCE_UNVERIFIED'
    return blocks, actual, source
