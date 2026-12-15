"""Only the Viewer socket can supply chart bytes and published PG calibration."""
import os
import sys

encoding = sys.stdin.buffer.raw.readline(16).rstrip(b"\n").decode("ascii")
if encoding not in ("auto", "utf-8-sig", "cp932", "gb18030"):
    raise SystemExit(1)
os.execv("/usr/bin/python3", [
    "/usr/bin/python3", "-IB", "/opt/taiko-da2/tja-runtime/calculate.py",
    "/opt/taiko-da2/final-1214/node", encoding, "--sql-calibration",
])
