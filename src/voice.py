"""
voice.py - UDP voice call server for real-time audio streaming.

Demonstrates why UDP is preferred over TCP for real-time voice: low latency
is more important than guaranteed delivery. Lost audio packets are skipped
(brief glitch) rather than waiting for TCP retransmission (audible delay).

Each active call is a lightweight UDP relay: the server receives audio
datagrams from one participant and immediately forwards them to the other.
This runs alongside src/server.py (TCP) on a separate UDP port.
"""

from __future__ import annotations

import argparse
import os
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any

HEADER_SEQ_SIZE = 4      # 4-byte big-endian sequence number per datagram
MAX_DATAGRAM = 65507     # Maximum safe UDP payload


@dataclass
class VoiceCall:
    """Tracks two UDP endpoints for an active voice call relay."""
    caller_addr: tuple[str, int]
    callee_addr: tuple[str, int] | None = None
    caller_name: str = ""
    callee_name: str = ""
    started_at: float = field(default_factory=time.monotonic)
    packets_relayed: int = 0

    def other(self, addr: tuple[str, int]) -> tuple[str, int] | None:
        if addr == self.caller_addr:
            return self.callee_addr
        if addr == self.callee_addr:
            return self.caller_addr
        return None


class UdpVoiceServer:
    """
    UDP relay for peer-to-peer voice calls via the server.

    Protocol (all over UDP, server port VOICE_PORT):
    - JOIN  datagram: b'JOIN:<call_id>:<username>'    (participant announces itself)
    - AUDIO datagram: b'CALL:<call_id>:' + 4-byte-seq + raw_pcm_or_opus_bytes
    - END   datagram: b'END:<call_id>'                (participant ends call)
    """

    def __init__(self, host: str = "0.0.0.0", port: int = 5001) -> None:
        self.host = host
        self.port = port
        self._sock: socket.socket | None = None
        self._calls: dict[str, VoiceCall] = {}
        self._lock = threading.Lock()
        self._running = threading.Event()

    def start(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((self.host, self.port))
        self._sock.settimeout(1.0)
        self._running.set()
        print(f"UDP Voice Server listening on {self.host}:{self.port}")

    def serve_forever(self) -> None:
        if self._sock is None:
            self.start()
        assert self._sock is not None

        while self._running.is_set():
            try:
                data, addr = self._sock.recvfrom(MAX_DATAGRAM)
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(
                target=self._handle_datagram,
                args=(data, addr),
                daemon=True,
            ).start()

    def stop(self) -> None:
        self._running.clear()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        print("UDP Voice Server stopped.")

    def _handle_datagram(self, data: bytes, addr: tuple[str, int]) -> None:
        assert self._sock is not None

        if data.startswith(b"JOIN:"):
            self._handle_join(data, addr)
        elif data.startswith(b"CALL:"):
            self._handle_audio(data, addr)
        elif data.startswith(b"END:"):
            self._handle_end(data, addr)

    def _handle_join(self, data: bytes, addr: tuple[str, int]) -> None:
        try:
            _, call_id, username = data.decode("utf-8").split(":", 2)
        except ValueError:
            return

        with self._lock:
            call = self._calls.get(call_id)
            if call is None:
                self._calls[call_id] = VoiceCall(
                    caller_addr=addr,
                    caller_name=username,
                )
                print(f"[voice] Call {call_id}: caller {username} joined from {addr}")
            elif call.callee_addr is None and addr != call.caller_addr:
                call.callee_addr = addr
                call.callee_name = username
                print(f"[voice] Call {call_id}: callee {username} joined from {addr}. Call active.")
                # Notify both sides the call is live
                assert self._sock is not None
                self._sock.sendto(b"READY:" + call_id.encode(), call.caller_addr)
                self._sock.sendto(b"READY:" + call_id.encode(), addr)

    def _handle_audio(self, data: bytes, addr: tuple[str, int]) -> None:
        # Format: b'CALL:<call_id>:' + 4-byte-seq + audio_bytes
        try:
            prefix, rest = data.split(b":", 2)[1], data.split(b":", 2)[2]
            call_id = prefix.decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return

        with self._lock:
            call = self._calls.get(call_id)
            if call is None:
                return
            dest = call.other(addr)
            if dest is None:
                return
            call.packets_relayed += 1

        assert self._sock is not None
        # Relay raw datagram immediately (no buffering - UDP latency priority)
        try:
            self._sock.sendto(data, dest)
        except OSError:
            pass

    def _handle_end(self, data: bytes, addr: tuple[str, int]) -> None:
        try:
            call_id = data.decode("utf-8").split(":", 1)[1]
        except (ValueError, UnicodeDecodeError):
            return

        with self._lock:
            call = self._calls.pop(call_id, None)
        if call is None:
            return

        assert self._sock is not None
        end_pkt = b"END:" + call_id.encode()
        for peer_addr in (call.caller_addr, call.callee_addr):
            if peer_addr and peer_addr != addr:
                try:
                    self._sock.sendto(end_pkt, peer_addr)
                except OSError:
                    pass
        duration = time.monotonic() - call.started_at
        print(
            f"[voice] Call {call_id} ended. Duration: {duration:.1f}s, "
            f"packets relayed: {call.packets_relayed}"
        )

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "active_calls": len(self._calls),
                "calls": [
                    {
                        "id": cid,
                        "caller": c.caller_name,
                        "callee": c.callee_name,
                        "packets_relayed": c.packets_relayed,
                        "duration_s": round(time.monotonic() - c.started_at, 1),
                    }
                    for cid, c in self._calls.items()
                ],
            }


def main() -> None:
    parser = argparse.ArgumentParser(description="UDP Voice Call Relay Server")
    parser.add_argument(
        "--host", default=os.getenv("VOICE_HOST", "0.0.0.0"),
        help="Bind IP address (default: 0.0.0.0)"
    )
    parser.add_argument(
        "--port", type=int, default=int(os.getenv("VOICE_PORT", "5001")),
        help="UDP port for voice relay (default: 5001)"
    )
    args = parser.parse_args()

    server = UdpVoiceServer(host=args.host, port=args.port)
    server.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutdown requested.")
    finally:
        server.stop()


if __name__ == "__main__":
    main()
