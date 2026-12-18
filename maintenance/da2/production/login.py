"""Root-only Miku socket. Authorize a renewal before appending its encrypted version."""
import socket
import struct

from da2.ops.renew import renew


def main():
    with socket.fromfd(0, socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != 0:
            return
        conn.settimeout(3)
        try:
            data = conn.makefile("rb").read(8193)
            response = renew(data.decode("ascii")) if 0 < len(data) <= 8192 else b"invalid"
        except Exception:
            response = b"retry"
        conn.sendall(response)


if __name__ == "__main__":
    main()
