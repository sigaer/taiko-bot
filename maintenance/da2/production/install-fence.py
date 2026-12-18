"""Keep the retired services disabled independently of the HTTP maintenance page."""
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from policy import ORDER, WATCH, require

BASE = Path('/etc/systemd/system')


def install():
    require(sys.flags.isolated and os.geteuid() == 0 and sys.argv[1:] == ['--apply'], 'usage')
    require(all(Path('/etc/taiko-da2', p).is_file() for p in ('maintenance', 'accepted-run.env')), 'closed scope')
    units = [u for u in ORDER + WATCH if not u.startswith(("taiko-da2-", "taiko-da2@"))]
    require(len(units) == 15, 'unexpected unit list')
    for unit in units:
        target = BASE / (unit + '.d')
        require(target.resolve(strict=True) == target and
                (target / '99-da2-maintenance.conf').read_bytes() == (HERE / '99-da2-maintenance.conf').read_bytes(),
                'maintenance drop-in drift')
        state = subprocess.check_output(['systemctl','show',unit,'-p','ActiveState','--value'],text=True)
        require(state.strip() == 'inactive', 'legacy unit running')
        guard = target / '99-da2-pg-only.conf'
        if guard.exists():
            require(guard.read_bytes() == (HERE / guard.name).read_bytes(), 'unexpected guard')
        else:
            subprocess.run(['install','-m644',HERE / guard.name,guard],check=True)
    for target in [BASE / 'taiko-da2-freeze.service', Path('/etc/taiko-da2/freeze.py')]:
        subprocess.run(['install','-m644',HERE / target.name,target],check=True)
    subprocess.run(['systemctl','daemon-reload'],check=True)
    for unit in units:
        paths = subprocess.check_output(['systemctl','show',unit,'-p','DropInPaths','--value'],text=True)
        require('99-da2-pg-only.conf' in paths, 'missing fence')
    print('retired service, socket and timer guards',len(units))


if __name__ == '__main__':
    install()
