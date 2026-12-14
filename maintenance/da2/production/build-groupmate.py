"""Replace the storage adapter of pinned nonebot-plugin-groupmate-taiko 0.1.0 at packaging."""
from hashlib import sha256
from pathlib import Path

source = Path('/opt/taiko-da2/wave3-1214/lib/nonebot_plugin_groupmate_taiko/__init__.py')
target = Path('/opt/taiko-da2/final-1214/lib/nonebot_plugin_groupmate_taiko/__init__.py')
body = source.read_bytes()
if (sha256(body).hexdigest() != 'd0476f2bcf81b4f18b73f7c3d858410507f68de8c2a87fe335dafeadfdb47354'
        or Path('/etc/taiko-da2/internal.env').exists() or target.resolve() != target or target.samefile(source)):
    raise SystemExit('unexpected groupmate package')
program = body.decode()
program = program[:program.index('# 当天零点')] + '''
from da2.groupmate import dump, load

def save(name, data):
    if taiko_save:
        dump(name, data)

record_taiko1_file = "record_taiko1"
record_taiko2_file = "record_taiko2"
protect_list_file = "list_protect"
group_switch_file = "group_switch"
record_taiko1 = load(record_taiko1_file, taiko_reset)
record_taiko2 = load(record_taiko2_file, taiko_reset)
protect_list = load(protect_list_file)
group_switch = load(group_switch_file)


''' + program[program.index('def is_group_enabled'):]
# There is no external CP source on this installation.
program = program[:program.index('waifu_cp_file =')] + '''def load_waifu_cp():
    return {}


''' + program[program.index('require("nonebot_plugin_apscheduler")'):]
program = program.replace('    record_taiko2 = {}\n',
    '    record_taiko2 = {}\n    save(record_taiko1_file, {})\n    save(record_taiko2_file, {})\n')
compile(program, str(target), 'exec')
target.write_text(program)
