"""
client.py - Terminal TCP chat client for multi-user group and direct messaging.

Connects to the TCP chat server, registers a username, and supports group
chat, group creation/joining, and 1-to-1 or 1-to-2+ direct messages.
"""

from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
from typing import Any

from src.protocol import FrameBuffer, encode_message


class TcpChatClient:
    """Interactive terminal client over a raw TCP socket."""

    def __init__(self, host: str, port: int, username: str) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.active_group = "general"
        self._sock: socket.socket | None = None
        self._running = threading.Event()
        self._send_lock = threading.Lock()

    def connect(self) -> None:
        """Open a TCP connection to the server and register the username."""
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.connect((self.host, self.port))
        self._running.set()
        self._send({"type": "register", "username": self.username})

    def _send(self, payload: dict[str, Any]) -> None:
        if self._sock is None:
            return
        data = encode_message(payload)
        with self._send_lock:
            self._sock.sendall(data)

    def run(self) -> None:
        """Start the receive thread and read user input from stdin."""
        self.connect()
        recv_thread = threading.Thread(target=self._receive_loop, daemon=True)
        recv_thread.start()

        print(f"Connected to {self.host}:{self.port} as '{self.username}'.")
        print("Commands: /create <group>, /join <group>, /leave <group>, /use <group>,")
        print("          /dm <user1[,user2,...]> <msg>, /list, /quit")

        try:
            while self._running.is_set():
                line = sys.stdin.readline()
                if not line:
                    break
                text = line.strip()
                if not text:
                    continue
                if not self._handle_input(text):
                    break
        except KeyboardInterrupt:
            pass
        finally:
            self.close()

    def _handle_input(self, text: str) -> bool:
        if text == "/quit":
            self._send({"type": "quit"})
            return False
        if text == "/list":
            self._send({"type": "list"})
            return True
        if text.startswith("/create "):
            group = text[8:].strip()
            self._send({"type": "group_create", "group": group})
            self.active_group = group.lower()
            return True
        if text.startswith("/join "):
            group = text[6:].strip()
            self._send({"type": "group_join", "group": group})
            self.active_group = group.lower()
            return True
        if text.startswith("/leave "):
            group = text[7:].strip()
            self._send({"type": "group_leave", "group": group})
            if self.active_group == group.lower():
                self.active_group = "general"
            return True
        if text.startswith("/use "):
            self.active_group = text[5:].strip().lower()
            print(f"[local] Active group set to #{self.active_group}")
            return True
        if text.startswith("/dm "):
            parts = text[4:].strip().split(" ", 1)
            if len(parts) < 2 or not parts[1].strip():
                print("[local] Usage: /dm <user1[,user2,...]> <message>")
                return True
            targets = [u.strip() for u in parts[0].split(",") if u.strip()]
            self._send({"type": "dm", "targets": targets, "text": parts[1].strip()})
            return True

        self._send({"type": "group_msg", "group": self.active_group, "text": text})
        return True

    def _receive_loop(self) -> None:
        assert self._sock is not None
        buffer = FrameBuffer()
        while self._running.is_set():
            try:
                chunk = self._sock.recv(4096)
            except OSError:
                break
            if not chunk:
                print("\n[system] Server closed the TCP connection.")
                break
            for msg, err in buffer.feed(chunk):
                if err:
                    print(f"\n[protocol error] {err}")
                elif msg:
                    self._display(msg)
        self._running.clear()

    @staticmethod
    def _display(msg: dict[str, Any]) -> None:
        mtype = msg.get("type")
        if mtype == "welcome":
            print(f"[welcome] {msg.get('message')}")
        elif mtype == "group_msg":
            print(f"[{msg.get('ts')}] #{msg.get('group')} <{msg.get('sender')}> {msg.get('text')}")
        elif mtype == "dm":
            targets = ", ".join(msg.get("targets", []))
            print(f"[{msg.get('ts')}] [DM -> {targets}] <{msg.get('sender')}> {msg.get('text')}")
        elif mtype == "state":
            users = ", ".join(msg.get("users", []))
            groups = ", ".join(f"#{g}({len(m)})" for g, m in msg.get("groups", {}).items())
            print(f"[state] Users: [{users}] | Groups: [{groups}]")
        elif mtype == "system":
            print(f"[system] {msg.get('text')}")
        elif mtype == "error":
            print(f"[error:{msg.get('code')}] {msg.get('message')}")

    def close(self) -> None:
        self._running.clear()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None


def main() -> None:
    parser = argparse.ArgumentParser(description="Terminal TCP Chat Client")
    parser.add_argument("--host", default=os.getenv("CHAT_HOST", "127.0.0.1"), help="Server IP or hostname")
    parser.add_argument("--port", type=int, default=int(os.getenv("CHAT_PORT", "5000")), help="Server TCP port")
    parser.add_argument("--username", required=True, help="Username (2-20 chars)")
    args = parser.parse_args()

    client = TcpChatClient(host=args.host, port=args.port, username=args.username)
    client.run()


if __name__ == "__main__":
    main()
