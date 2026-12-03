"""
smoke_test.py - Post-deploy smoke test for live HTTPS Web UI and raw TCP chat server.
"""

from __future__ import annotations

import argparse
import json
import socket
import time
import urllib.request


def check_https(host: str) -> None:
    """Verify the HTTPS Web UI and /api/ice endpoint respond with HTTP 200."""
    base_url = f"https://{host}"
    with urllib.request.urlopen(base_url, timeout=10) as resp:
        if resp.status != 200:
            raise RuntimeError(f"GET {base_url} returned HTTP {resp.status}")
        html = resp.read().decode("utf-8", errors="replace")
        if "TCP Multi-User Chat" not in html:
            raise RuntimeError("Unexpected HTML response from Web UI")
    print(f"[OK] GET {base_url} -> 200")

    ice_url = f"{base_url}/api/ice"
    with urllib.request.urlopen(ice_url, timeout=10) as resp:
        if resp.status != 200:
            raise RuntimeError(f"GET {ice_url} returned HTTP {resp.status}")
        data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data.get("iceServers"), list) or not data["iceServers"]:
            raise RuntimeError("Missing iceServers list from /api/ice")
    print(f"[OK] GET {ice_url} -> {len(data['iceServers'])} ICE servers")


def check_tcp(host: str, port: int) -> None:
    """Verify raw TCP socket handshake, register, welcome frame, and clean quit."""
    username = f"smoke_{int(time.time()) % 100000}"
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(8.0)
    try:
        sock.connect((host, port))
        sock.sendall((json.dumps({"type": "register", "username": username}) + "\n").encode("utf-8"))

        buf = bytearray()
        welcomed = False
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline and not welcomed:
            chunk = sock.recv(4096)
            if not chunk:
                break
            buf.extend(chunk)
            while b"\n" in buf:
                idx = buf.find(b"\n")
                line = bytes(buf[:idx]).decode("utf-8", errors="replace").strip()
                del buf[: idx + 1]
                if not line:
                    continue
                msg = json.loads(line)
                if msg.get("type") == "welcome" and msg.get("username") == username:
                    welcomed = True
                    break

        if not welcomed:
            raise RuntimeError("Did not receive welcome frame from TCP server")

        sock.sendall((json.dumps({"type": "quit"}) + "\n").encode("utf-8"))
        print(f"[OK] TCP {host}:{port} -> registered '{username}', received welcome, quit cleanly")
    finally:
        sock.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Live deployment smoke test")
    parser.add_argument("--host", default="16.171.1.43.nip.io", help="Public hostname")
    parser.add_argument("--port", type=int, default=5000, help="Raw TCP chat server port")
    args = parser.parse_args()

    check_https(args.host)
    check_tcp(args.host, args.port)
    print("All live smoke tests passed.")


if __name__ == "__main__":
    main()
