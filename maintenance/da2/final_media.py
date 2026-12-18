"""Two renamed ESE resources still referenced by their former exact catalog paths."""
from hashlib import sha256
from pathlib import Path
import os
import pwd
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from final_assets import BASE, SOURCES, RUN, require
from wave3 import PIN

REVISION = '40116c498fb2a17f393f8ea2f2ebfb10623e6361'
EXPECTED = {
    '827': ('9753c20b10478544e37439cf4c24d5cf8c4cc2e2ec32c8d557dfc1892e319259',
            '989774c81a597fa9c43005a4161e84d0d9f9c36c39ee034b32ca131ff3e020e2'),
    '100832': ('a4c2e4c4e293b3377aee0c11ad5661e63208203efd385f727ba5bb3524459f1f',
               '2a3ed882aa5c1576e0640a7a46a02aa44a837e9584f17c2896d04ab70de4d4f2'),
}


def sources():
    command = ['/usr/sbin/runuser','-u','taiko-pg','--','/opt/taiko-pg/16.16/bin/psql','-XwqAt',
               '-h','/run/taiko-da2-pg','-p','55432','-d','taiko_da2','-U','taiko_db_admin']
    sql = """BEGIN READ ONLY;
        SELECT attributes->>'id', attributes->>'song_name_jp',attributes->>'tja_path',attributes->>'audio_path'
        FROM catalog.item,pg_control_system() WHERE name='song_data.json' AND attributes->>'id' IN ('827','100832')
        AND coalesce(attributes->>'resource_source','ese')='ese' AND run_id='%s' AND system_identifier::text='%s';
        COMMIT""" % (RUN, PIN)
    lines = subprocess.check_output(command+['-c',sql], text=True, cwd='/').splitlines()
    require(len(lines)==2 and {line.split('|')[0] for line in lines}==EXPECTED.keys())
    for line in lines:
        sid, title, chart, audio = line.split('|')
        require(Path(chart).with_suffix('.ogg') == Path(audio))
        for rel,digest in zip((audio,chart),reversed(EXPECTED[sid])):
            target = BASE / 'ese' / rel
            require(not Path(rel).is_absolute() and '..' not in target.parts and target.resolve()==target)
            body = subprocess.check_output(['git','cat-file','blob',REVISION+':'+rel],cwd=SOURCES['ese'])
            require(sha256(body).hexdigest()==digest)
            if rel==audio:
                _,oid,size=body.decode('ascii').splitlines()
                key=oid.removeprefix('oid sha256:')
                obj=SOURCES['ese']/'.git/lfs/objects'/key[:2]/key[2:4]/key
                require(obj.resolve(strict=True)==obj and obj.stat().st_size==int(size.removeprefix('size ')))
                body=obj.read_bytes()
                require(sha256(body).hexdigest()==key and body.startswith(b'OggS'))
            if rel==chart:
                info = body.decode('utf-8-sig').splitlines()
                require('TITLEJA:'+title in info and 'WAVE:'+Path(audio).name in info)
            yield target,body


def main():
    require(sys.flags.isolated and os.geteuid()==0 and sys.argv[1:] == ['--apply'])
    require(Path('/etc/taiko-da2/maintenance').is_file())
    gid = pwd.getpwnam('taiko-viewer').pw_gid
    for target,body in list(sources()):
        if not target.parent.exists():
            target.parent.mkdir(mode=0o750)
            os.chown(target.parent,0,gid)
        if not target.exists():
            with target.open('xb') as f:
                os.fchown(f.fileno(),0,gid)
                f.write(body)
                f.flush()
                os.fchmod(f.fileno(),0o440)
        require(target.read_bytes()==body)
    print('verified 2 ESE pairs, PG paths, titles, WAVE and SHA-256')


if __name__ == '__main__':
    main()
