"""The pre-forked Viewer workers, with a harmless entry instead of a database."""
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ENTRY = '''
import os, sys, time
LOADED = os.getpid()
def main():
    line = sys.stdin.buffer.readline().decode().strip()
    if line == "fail":
        raise ValueError("bad request")
    if line == "slow":
        time.sleep(1.5)
    print(LOADED, os.getpid(), os.environ.get("TAIKO_USERDATA_DIR"), len(CACHE), flush=True)
CACHE = []
def fill():
    CACHE.append(1)
'''
DRIVER = '''
import os, socket, sys
from da2.ops import warm
path = sys.argv[1]
warm.SERVICES = {"fake": warm.Service(path, "fake_entry", limit=3, spare=1, deadline=20,
    caches=("fake_entry:fill",), private=True)}
sock = socket.socket(socket.AF_UNIX); sock.bind(path); sock.listen(16)
if sock.fileno() != 3:
    os.dup2(sock.fileno(), 3); sock.close()
else:
    sock.detach()
os.environ.update(LISTEN_PID=str(os.getpid()), LISTEN_FDS="1", TAIKO_USERDATA_DIR="/tmp/da2/userdata")
warm.Parent("fake").run()
'''


@pytest.fixture
def worker(tmp_path):
    (tmp_path / "fake_entry.py").write_text(ENTRY)
    (tmp_path / "driver.py").write_text(DRIVER)
    path = str(tmp_path / "w.sock")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(tmp_path), str(REPO), os.environ.get("PYTHONPATH", "")]))
    process = subprocess.Popen([sys.executable, "-B", str(tmp_path / "driver.py"), path], env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if not process.stdout.readline().startswith("ready"):
        pytest.fail(process.communicate()[1][-2000:])
    yield process, path
    if process.poll() is None:
        process.kill()
    process.communicate()


def send(path, text):
    client = socket.socket(socket.AF_UNIX)
    client.settimeout(15)
    client.connect(path)
    client.sendall(text.encode() + b"\n")
    return client


def read(client):
    data = b""
    while part := client.recv(4096):
        data += part
    client.close()
    return data.decode().split()


def ask(path, text="hello"):
    return read(send(path, text))


def test_each_request_has_its_own_process_and_directory(worker):
    process, path = worker
    answers = [ask(path) for _ in range(4)]
    assert {answer[0] for answer in answers} == {str(process.pid)}, "imports happen once, in the parent"
    assert len({answer[1] for answer in answers}) == 4
    for _, pid, directory, cached in answers:
        assert directory == f"/tmp/request-{pid}/userdata" and int(cached) <= 1
        assert not Path(f"/tmp/request-{pid}").exists()
    time.sleep(0.5)
    assert ask(path)[3] == "1", "a waiting child fills its caches"


def test_failure_is_an_empty_answer_and_the_next_request_works(worker):
    _, path = worker
    assert ask(path, "fail") == []
    assert ask(path)


def test_requests_run_together_up_to_the_limit(worker):
    _, path = worker
    start = time.monotonic()
    clients = [send(path, "slow") for _ in range(4)]
    assert all(read(client) for client in clients)
    assert 2.9 < time.monotonic() - start < 6, "three together, then the fourth"


def test_stopping_finishes_the_current_request(worker):
    process, path = worker
    client = send(path, "slow")
    time.sleep(0.4)
    process.send_signal(signal.SIGTERM)
    assert read(client)
    assert process.wait(10) == 0
