"""
test_chat.py - Integration tests for the multi-user TCP chat server.

Tests 4 simultaneous clients, group creation/messaging, 1-to-1 and 1-to-2
direct messages, malformed input handling, abrupt disconnects, and reconnects.
"""

from __future__ import annotations

import logging
import socket
import threading
import time
import unittest
from typing import Any

from src.protocol import FrameBuffer, encode_message
from src.server import ChatServer


class TestClientHelper:
    """Minimal synchronous TCP test client using FrameBuffer."""

    def __init__(self, host: str, port: int) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.settimeout(3.0)
        self.sock.connect((host, port))
        self.buf = FrameBuffer()
        self.inbox: list[dict[str, Any]] = []

    def send(self, payload: dict[str, Any]) -> None:
        self.sock.sendall(encode_message(payload))

    def recv_until(self, predicate, timeout: float = 5.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        for idx, msg in enumerate(self.inbox):
            if predicate(msg):
                return self.inbox.pop(idx)

        while time.monotonic() < deadline:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("Server closed connection unexpectedly.")
            for msg, err in self.buf.feed(chunk):
                if err:
                    continue
                assert msg is not None
                self.inbox.append(msg)
            for idx, msg in enumerate(self.inbox):
                if predicate(msg):
                    return self.inbox.pop(idx)
        raise TimeoutError("Timed out waiting for expected server frame.")

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


class TestChatIntegration(unittest.TestCase):
    def setUp(self) -> None:
        logger = logging.getLogger("test_tcp_chat")
        logger.handlers.clear()
        logger.addHandler(logging.NullHandler())
        self.server = ChatServer(host="127.0.0.1", port=0, logger=logger)
        self.server.start()
        self.port = self.server.actual_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.clients: list[TestClientHelper] = []

    def tearDown(self) -> None:
        for client in self.clients:
            client.close()
        self.server.stop()
        self.thread.join(timeout=2.0)

    def _connect_user(self, username: str) -> TestClientHelper:
        c = TestClientHelper("127.0.0.1", self.port)
        self.clients.append(c)
        c.send({"type": "register", "username": username})
        welcome = c.recv_until(lambda m: m.get("type") == "welcome")
        self.assertEqual(welcome["username"], username)
        return c

    def test_multi_client_groups_dm_and_reconnect(self) -> None:
        alice = self._connect_user("alice")
        bob = self._connect_user("bob")
        charlie = self._connect_user("charlie")
        dave = self._connect_user("dave")

        # Group creation & join
        alice.send({"type": "group_create", "group": "lab1"})
        alice.recv_until(lambda m: m.get("type") == "system" and "created group #lab1" in m.get("text", ""))
        bob.send({"type": "group_join", "group": "lab1"})
        bob.recv_until(lambda m: m.get("type") == "system" and "Joined group #lab1" in m.get("text", ""))

        alice.send({"type": "group_msg", "group": "lab1", "text": "group hello"})
        bob_grp = bob.recv_until(lambda m: m.get("type") == "group_msg" and m.get("group") == "lab1")
        self.assertEqual(bob_grp["text"], "group hello")
        self.assertEqual(bob_grp["sender"], "alice")

        # 1-to-1 DM
        alice.send({"type": "dm", "targets": ["bob"], "text": "secret 1-to-1"})
        bob_dm = bob.recv_until(lambda m: m.get("type") == "dm" and m.get("text") == "secret 1-to-1")
        self.assertEqual(bob_dm["targets"], ["bob"])

        # 1-to-2 DM
        alice.send({"type": "dm", "targets": ["bob", "charlie"], "text": "secret 1-to-2"})
        bob_dm2 = bob.recv_until(lambda m: m.get("type") == "dm" and m.get("text") == "secret 1-to-2")
        charlie_dm2 = charlie.recv_until(lambda m: m.get("type") == "dm" and m.get("text") == "secret 1-to-2")
        self.assertEqual(bob_dm2["targets"], ["bob", "charlie"])
        self.assertEqual(charlie_dm2["targets"], ["bob", "charlie"])

        # Malformed input does not crash server
        dave.sock.sendall(b"{bad json\n")
        err_msg = dave.recv_until(lambda m: m.get("type") == "error")
        self.assertEqual(err_msg["code"], "MALFORMED_FRAME")

        # Abrupt disconnect & reconnect while others stay connected
        bob.close()
        alice.recv_until(lambda m: m.get("type") == "system" and "bob left the chat" in m.get("text", ""))

        bob_reconnected = self._connect_user("bob")
        bob_reconnected.send({"type": "group_msg", "group": "general", "text": "back online"})
        charlie_msg = charlie.recv_until(lambda m: m.get("type") == "group_msg" and m.get("text") == "back online")
        self.assertEqual(charlie_msg["sender"], "bob")


if __name__ == "__main__":
    unittest.main()
