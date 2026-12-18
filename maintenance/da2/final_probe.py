"""Check compiled loopback applications from their network namespaces. No auth tokens."""
from io import BytesIO
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

def inspect(service, name):
    return subprocess.check_output(["systemctl", "show", "taiko-da2@" + service + ".service",
                                    "--property=" + name, "--value"], text=True).strip()


def fetch(service, path, status=200):
    pid = int(inspect(service, "MainPID"))
    assert pid > 1 and inspect(service, "PrivateNetwork") == "yes"
    port = 3100 if service == "viewer" else 37564
    data = subprocess.check_output(["nsenter", "-t", str(pid), "-n", "curl", "--noproxy", "*",
                                    "--max-time", "45", "-sS", "-w", "%{http_code}",
                                    f"http://127.0.0.1:{port}{path}"])
    print(service, path, data[-3:].decode(), len(data)-3, flush=True)
    assert int(data[-3:]) == status
    return data[:-3]


def main():
    for name in ["bot","viewer","worker","timer","sync"]:
        pid = int(inspect(name, "MainPID"))
        assert pid > 1 and inspect(name,"User") == "taiko-" + name
        assert inspect(name, "PrivateNetwork") == "yes" and inspect(name,"ProtectSystem") == "strict"
        root = Path("/proc", str(pid), "root")
        assert not (root / "home/sigaer").exists()
        assert not (root / "run/mysqld/mysql.sock").exists()
        assert not (root / "tmp/mysql.sock").exists()
        print(name, "isolated", "restarts", inspect(name,"NRestarts"))
    fetch("bot", "/", 404)
    assert json.loads(fetch("viewer","/api/taiko/manifest"))["datasets"]
    assert json.loads(fetch("viewer","/api/forum/home"))["sections"]
    fetch("viewer","/annual",410)
    fetch("viewer","/api/account/profile",401)
    for song in (1156,1094,127):
        with ZipFile(BytesIO(fetch("viewer",f"/api/content/songs/{song}/tja-package"))) as archive:
            assert archive.testzip() is None
            assert {Path(n).suffix.lower() for n in archive.namelist()} >= {".tja",".ogg"}
    assert not Path("/proc",inspect("viewer","MainPID"),"root/tmp/da2-legacy").exists()
    print("verified three ZIPs, no observed legacy access")


if __name__ == "__main__":
    main()
