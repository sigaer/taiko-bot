"""Only a temporary Nginx on a private Unix socket. No production includes or signals."""
from http.client import HTTPConnection
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import unittest

EDGE = Path(__file__).resolve().parents[2] / "maintenance/da2/edge"
NGINX = shutil.which("nginx") or "/www/server/nginx/sbin/nginx"


@unittest.skipUnless(Path(NGINX).is_file(), "Nginx unavailable")
class EdgeTest(unittest.TestCase):
    def test_edge(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "open"
            sock = str(root / "edge.sock")
            cases = {
                "viewer": (["/", "/api/taiko/manifest", "/oidc/", "/_nuxt/x", "/qqbot-cache/taiko/x"],
                           ["/qqbot-cache/pjsk/keep"]),
                "forum": (["/", "/qqbot-cache/taiko/x"], []),
                "upload": (["/uploadTaikoLogin", "/uploadTaikoLogin?q=1", "/upload%54aikoLogin"],
                           ["/uploadSuite", "/api/haruki/"]),
                "sakura": (["/api/public-score/by-token"], ["/pjsk/", "/api/blacklist/"]),
            }
            config = ["daemon off; master_process off; pid nginx.pid; error_log stderr; events {}",
                      "http { access_log off;"]
            for name in cases:
                fragment = (EDGE / (name + ".inc")).read_text().replace("/run/taiko-da2-edge.open", str(marker))
                config += ["server { listen unix:" + sock + "; server_name " + name + ";",
                           fragment, "return 204; }"]
            config.append("}")
            (root / "logs").mkdir()
            (root / "nginx.conf").write_text("\n".join(config))
            argv = [NGINX, "-p", str(root) + "/", "-c", "nginx.conf", "-e", "stderr"]
            subprocess.run([*argv, "-t"], check=True, capture_output=True)
            with subprocess.Popen(argv, stderr=subprocess.PIPE) as proc:
                try:
                    for _ in range(100):
                        if Path(sock).exists() or proc.poll() is not None:
                            break
                        time.sleep(0.02)
                    if proc.poll() is not None:
                        self.fail(proc.stderr.read().decode())
                    for closed in (True, False, True):
                        marker.unlink(missing_ok=True) if closed else marker.touch()
                        for name, (block, keep) in cases.items():
                            for uri in block + keep:
                                with self.subTest(closed=closed, host=name, uri=uri):
                                    client = HTTPConnection(name, timeout=2)
                                    with socket.socket(socket.AF_UNIX) as stream:
                                        stream.settimeout(2)
                                        stream.connect(sock)
                                        client.sock = stream
                                        client.request("POST" if name == "upload" else "GET", uri)
                                        response = client.getresponse()
                                        disabled = closed and uri in block
                                        self.assertEqual(response.status, 503 if disabled else 204)
                                        if disabled:
                                            self.assertEqual(response.getheader("Retry-After"), "900")
                                            self.assertEqual(response.getheader("Cache-Control"), "no-store")
                                        response.read()
                finally:
                    proc.terminate()
                    proc.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
