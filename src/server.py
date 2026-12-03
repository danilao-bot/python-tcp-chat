"""
server.py - Multi-user TCP chat server using sockets and threads.

Accepts concurrent TCP client connections, manages usernames and groups,
routes group messages and 1-to-1 / 1-to-2+ direct messages, handles clean
and abrupt disconnects, and logs connection lifecycle and protocol errors.
"""

from __future__ import annotations

import argparse
import logging
import os
import socket
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from src.protocol import (
    FrameBuffer,
    encode_message,
    validate_group_name,
    validate_text,
    validate_username,
    validate_voice_note,
)

DEFAULT_GROUP = "general"


@dataclass
class ClientSession:
    """Tracks a connected TCP client socket and its send lock."""

    sock: socket.socket
    address: tuple[str, int]
    username: str | None = None
    send_lock: threading.Lock = field(default_factory=threading.Lock)

    def send(self, payload: dict[str, Any]) -> bool:
        """Thread-safe framed send; returns False if the socket fails."""
        data = encode_message(payload)
        with self.send_lock:
            try:
                self.sock.sendall(data)
                return True
            except OSError:
                return False


class ChatServer:
    """Multi-user TCP chat server with groups and multi-recipient DMs."""

    def __init__(self, host: str = "0.0.0.0", port: int = 5000, logger: logging.Logger | None = None) -> None:
        self.host = host
        self.port = port
        self.logger = logger or logging.getLogger("tcp_chat_server")

        self._server_sock: socket.socket | None = None
        self._running = threading.Event()
        self._lock = threading.RLock()
        self._clients_by_sock: dict[socket.socket, ClientSession] = {}
        self._clients_by_name: dict[str, ClientSession] = {}
        self._groups: dict[str, set[str]] = {DEFAULT_GROUP: set()}

    @property
    def actual_port(self) -> int:
        """Return the bound TCP port (useful when initialized with port=0)."""
        if self._server_sock is None:
            return self.port
        return int(self._server_sock.getsockname()[1])

    def start(self) -> None:
        """Bind the listening TCP socket and begin accepting connections."""
        self._server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server_sock.bind((self.host, self.port))
        self._server_sock.listen(32)
        self._server_sock.settimeout(1.0)
        self._running.set()
        self.logger.info("TCP chat server listening on %s:%s", self.host, self.actual_port)

    def serve_forever(self) -> None:
        """Accept incoming TCP connections until stop() is called."""
        if self._server_sock is None:
            self.start()
        assert self._server_sock is not None

        while self._running.is_set():
            try:
                client_sock, addr = self._server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            session = ClientSession(sock=client_sock, address=addr)
            with self._lock:
                self._clients_by_sock[client_sock] = session

            self.logger.info("Accepted TCP connection from %s:%s", addr[0], addr[1])
            thread = threading.Thread(target=self._handle_client, args=(session,), daemon=True)
            thread.start()

    def stop(self) -> None:
        """Shut down the listening socket and close all active client sockets."""
        self._running.clear()
        if self._server_sock is not None:
            try:
                self._server_sock.close()
            except OSError:
                pass
            self._server_sock = None

        with self._lock:
            sockets = list(self._clients_by_sock.keys())
        for sock in sockets:
            try:
                sock.close()
            except OSError:
                pass
        self.logger.info("TCP chat server stopped.")

    def _handle_client(self, session: ClientSession) -> None:
        buffer = FrameBuffer()
        disconnect_reason = "closed connection"
        try:
            while self._running.is_set():
                try:
                    chunk = session.sock.recv(4096)
                except ConnectionResetError:
                    disconnect_reason = "abrupt reset (RST)"
                    break
                except OSError as exc:
                    disconnect_reason = f"socket error ({exc})"
                    break

                if not chunk:
                    disconnect_reason = "graceful EOF (FIN)"
                    break

                for msg, err in buffer.feed(chunk):
                    if err is not None:
                        self.logger.warning("Protocol error from %s:%s: %s", session.address[0], session.address[1], err)
                        session.send({"type": "error", "code": "MALFORMED_FRAME", "message": err})
                        continue
                    assert msg is not None
                    if not self._dispatch_message(session, msg):
                        disconnect_reason = "client quit"
                        return
        finally:
            self._cleanup_client(session, disconnect_reason)

    def _dispatch_message(self, session: ClientSession, msg: dict[str, Any]) -> bool:
        """Handle one validated message. Returns False if client requested quit."""
        msg_type = msg["type"]

        if msg_type == "quit":
            session.send({"type": "system", "text": "Disconnected by client request."})
            return False

        if msg_type == "register":
            self._handle_register(session, msg)
            return True

        if session.username is None:
            session.send({"type": "error", "code": "NOT_REGISTERED", "message": "Register a username first."})
            return True

        handlers = {
            "group_create": self._handle_group_create,
            "group_join": self._handle_group_join,
            "group_leave": self._handle_group_leave,
            "group_msg": self._handle_group_msg,
            "dm": self._handle_dm,
            "voice_note": self._handle_voice_note,
            "call_request": self._handle_call_request,
            "call_answer": self._handle_call_signal,
            "call_reject": self._handle_call_signal,
            "call_end": self._handle_call_signal,
            "call_signal": self._handle_call_signal,
            "list": self._handle_list,
        }
        handler = handlers.get(msg_type)
        if handler is None:
            session.send({"type": "error", "code": "UNKNOWN_TYPE", "message": f"Unsupported message type '{msg_type}'."})
            return True

        handler(session, msg)
        return True

    def _handle_register(self, session: ClientSession, msg: dict[str, Any]) -> None:
        if session.username is not None:
            session.send({"type": "error", "code": "ALREADY_REGISTERED", "message": "Username already set."})
            return

        ok, result = validate_username(msg.get("username"))
        if not ok:
            session.send({"type": "error", "code": "INVALID_USERNAME", "message": result})
            return

        with self._lock:
            if result in self._clients_by_name:
                session.send({"type": "error", "code": "USERNAME_TAKEN", "message": f"Username '{result}' is already online."})
                return
            session.username = result
            self._clients_by_name[result] = session
            self._groups[DEFAULT_GROUP].add(result)
            state = self._snapshot_state()

        self.logger.info("User '%s' registered from %s:%s", result, session.address[0], session.address[1])
        session.send({
            "type": "welcome",
            "username": result,
            "users": state["users"],
            "groups": state["groups"],
            "message": f"Connected as {result}. Joined #{DEFAULT_GROUP}.",
        })
        self._broadcast_state()
        self._broadcast_system(f"{result} joined the chat.", exclude=result)

    def _handle_group_create(self, session: ClientSession, msg: dict[str, Any]) -> None:
        ok, group = validate_group_name(msg.get("group"))
        if not ok:
            session.send({"type": "error", "code": "INVALID_GROUP", "message": group})
            return

        assert session.username is not None
        with self._lock:
            if group in self._groups:
                session.send({"type": "error", "code": "GROUP_EXISTS", "message": f"Group '#{group}' already exists."})
                return
            self._groups[group] = {session.username}

        self.logger.info("Group '#%s' created by '%s'", group, session.username)
        self._broadcast_state()
        self._broadcast_system(f"{session.username} created group #{group}.")

    def _handle_group_join(self, session: ClientSession, msg: dict[str, Any]) -> None:
        ok, group = validate_group_name(msg.get("group"))
        if not ok:
            session.send({"type": "error", "code": "INVALID_GROUP", "message": group})
            return

        assert session.username is not None
        with self._lock:
            if group not in self._groups:
                session.send({"type": "error", "code": "GROUP_NOT_FOUND", "message": f"Group '#{group}' does not exist."})
                return
            self._groups[group].add(session.username)

        self._broadcast_state()
        session.send({"type": "system", "text": f"Joined group #{group}."})

    def _handle_group_leave(self, session: ClientSession, msg: dict[str, Any]) -> None:
        ok, group = validate_group_name(msg.get("group"))
        if not ok:
            session.send({"type": "error", "code": "INVALID_GROUP", "message": group})
            return

        if group == DEFAULT_GROUP:
            session.send({"type": "error", "code": "CANNOT_LEAVE_DEFAULT", "message": f"Cannot leave #{DEFAULT_GROUP}."})
            return

        assert session.username is not None
        with self._lock:
            members = self._groups.get(group)
            if members is None or session.username not in members:
                session.send({"type": "error", "code": "NOT_IN_GROUP", "message": f"You are not in #{group}."})
                return
            members.discard(session.username)

        self._broadcast_state()
        session.send({"type": "system", "text": f"Left group #{group}."})

    def _handle_group_msg(self, session: ClientSession, msg: dict[str, Any]) -> None:
        ok_g, group = validate_group_name(msg.get("group", DEFAULT_GROUP))
        if not ok_g:
            session.send({"type": "error", "code": "INVALID_GROUP", "message": group})
            return

        ok_t, text = validate_text(msg.get("text"))
        if not ok_t:
            session.send({"type": "error", "code": "INVALID_MESSAGE", "message": text})
            return

        assert session.username is not None
        with self._lock:
            members = self._groups.get(group)
            if members is None:
                session.send({"type": "error", "code": "GROUP_NOT_FOUND", "message": f"Group '#{group}' does not exist."})
                return
            if session.username not in members:
                session.send({"type": "error", "code": "NOT_IN_GROUP", "message": f"Join #{group} before sending messages."})
                return
            recipients = [self._clients_by_name[name] for name in members if name in self._clients_by_name]

        payload = {
            "type": "group_msg",
            "group": group,
            "sender": session.username,
            "text": text,
            "ts": datetime.now().strftime("%H:%M:%S"),
        }
        for target in recipients:
            target.send(payload)

    def _handle_dm(self, session: ClientSession, msg: dict[str, Any]) -> None:
        raw_targets = msg.get("targets")
        if not isinstance(raw_targets, list) or not raw_targets:
            session.send({"type": "error", "code": "INVALID_TARGETS", "message": "Provide at least one target username."})
            return

        ok_t, text = validate_text(msg.get("text"))
        if not ok_t:
            session.send({"type": "error", "code": "INVALID_MESSAGE", "message": text})
            return

        assert session.username is not None
        cleaned_targets: list[str] = []
        for item in raw_targets:
            if not isinstance(item, str):
                session.send({"type": "error", "code": "INVALID_TARGETS", "message": "Target usernames must be strings."})
                return
            name = item.strip()
            if name and name != session.username and name not in cleaned_targets:
                cleaned_targets.append(name)

        if not cleaned_targets:
            session.send({"type": "error", "code": "INVALID_TARGETS", "message": "Select at least one other online user."})
            return

        with self._lock:
            missing = [name for name in cleaned_targets if name not in self._clients_by_name]
            if missing:
                session.send({"type": "error", "code": "USER_OFFLINE", "message": f"User(s) not online: {', '.join(missing)}."})
                return
            recipients = [self._clients_by_name[name] for name in cleaned_targets]

        payload = {
            "type": "dm",
            "sender": session.username,
            "targets": cleaned_targets,
            "text": text,
            "ts": datetime.now().strftime("%H:%M:%S"),
        }
        session.send(payload)
        for target in recipients:
            target.send(payload)

    def _handle_list(self, session: ClientSession, _msg: dict[str, Any]) -> None:
        state = self._snapshot_state()
        session.send({"type": "state", "users": state["users"], "groups": state["groups"]})

    def _handle_voice_note(self, session: ClientSession, msg: dict[str, Any]) -> None:
        """Forward a base64-encoded voice note over TCP to group or DM targets."""
        ok_a, audio = validate_voice_note(msg.get("audio"))
        if not ok_a:
            session.send({"type": "error", "code": "INVALID_VOICE_NOTE", "message": audio})
            return

        mime = msg.get("mime", "audio/webm")
        assert session.username is not None

        raw_targets = msg.get("targets")
        group = msg.get("group")

        payload = {
            "type": "voice_note",
            "sender": session.username,
            "audio": audio,
            "mime": mime,
            "ts": datetime.now().strftime("%H:%M:%S"),
        }

        if raw_targets:
            # DM voice note (1-to-1 or 1-to-2)
            if not isinstance(raw_targets, list):
                session.send({"type": "error", "code": "INVALID_TARGETS", "message": "Targets must be a list."})
                return
            payload["targets"] = raw_targets
            with self._lock:
                missing = [t for t in raw_targets if t not in self._clients_by_name]
                if missing:
                    session.send({"type": "error", "code": "USER_OFFLINE", "message": f"User(s) offline: {', '.join(missing)}."})
                    return
                recipients = [self._clients_by_name[t] for t in raw_targets]
            session.send(payload)
            for r in recipients:
                r.send(payload)
        else:
            # Group voice note
            ok_g, grp = validate_group_name(group or "general")
            if not ok_g:
                session.send({"type": "error", "code": "INVALID_GROUP", "message": grp})
                return
            payload["group"] = grp
            with self._lock:
                members = self._groups.get(grp)
                if members is None or session.username not in members:
                    session.send({"type": "error", "code": "NOT_IN_GROUP", "message": f"Join #{grp} first."})
                    return
                recipients = [self._clients_by_name[n] for n in members if n in self._clients_by_name]
            for r in recipients:
                r.send(payload)

        self.logger.info("Voice note from '%s' forwarded (%d bytes base64).", session.username, len(audio))

    def _handle_call_request(self, session: ClientSession, msg: dict[str, Any]) -> None:
        """Signal a voice call request to a target user over TCP control channel."""
        assert session.username is not None
        target = str(msg.get("target", "")).strip()
        udp_port = msg.get("udp_port")
        with self._lock:
            target_sess = self._clients_by_name.get(target)
        if not target_sess:
            session.send({"type": "error", "code": "USER_OFFLINE", "message": f"'{target}' is not online."})
            return
        call_type = "video" if msg.get("call_type") == "video" else "voice"
        target_sess.send({
            "type": "call_request",
            "caller": session.username,
            "call_type": call_type,
            "udp_port": udp_port,
            "signal": msg.get("signal"),
            "ts": datetime.now().strftime("%H:%M:%S"),
        })
        self.logger.info("Call request (%s): '%s' -> '%s' (UDP port %s)", call_type, session.username, target, udp_port)

    def _handle_call_signal(self, session: ClientSession, msg: dict[str, Any]) -> None:
        """Forward call answer, reject, or end signals between two users."""
        assert session.username is not None
        target = str(msg.get("target", "")).strip()
        with self._lock:
            target_sess = self._clients_by_name.get(target)
        if not target_sess:
            return
        payload = dict(msg)
        payload["from"] = session.username
        target_sess.send(payload)

    def _cleanup_client(self, session: ClientSession, reason: str) -> None:
        username = session.username
        with self._lock:
            self._clients_by_sock.pop(session.sock, None)
            if username and self._clients_by_name.get(username) is session:
                del self._clients_by_name[username]
                for members in self._groups.values():
                    members.discard(username)
        try:
            session.sock.close()
        except OSError:
            pass

        self.logger.info(
            "Disconnected %s (%s:%s) - %s",
            username or "<unregistered>",
            session.address[0],
            session.address[1],
            reason,
        )
        if username:
            self._broadcast_state()
            self._broadcast_system(f"{username} left the chat ({reason}).")

    def _snapshot_state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "users": sorted(self._clients_by_name.keys()),
                "groups": {name: sorted(members) for name, members in sorted(self._groups.items())},
            }

    def _broadcast_state(self) -> None:
        state = self._snapshot_state()
        payload = {"type": "state", "users": state["users"], "groups": state["groups"]}
        with self._lock:
            sessions = list(self._clients_by_name.values())
        for client in sessions:
            client.send(payload)

    def _broadcast_system(self, text: str, exclude: str | None = None) -> None:
        payload = {"type": "system", "text": text}
        with self._lock:
            sessions = [s for name, s in self._clients_by_name.items() if name != exclude]
        for client in sessions:
            client.send(payload)


def configure_logging(level_name: str, log_file: str | None) -> logging.Logger:
    """Configure console and optional file logging for the server."""
    level = getattr(logging, level_name.upper(), logging.INFO)
    logger = logging.getLogger("tcp_chat_server")
    logger.setLevel(level)
    logger.handlers.clear()

    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    logger.addHandler(console)

    if log_file:
        os.makedirs(os.path.dirname(log_file) or ".", exist_ok=True)
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger


def main() -> None:
    parser = argparse.ArgumentParser(description="Multi-user TCP Chat Server")
    parser.add_argument("--host", default=os.getenv("CHAT_HOST", "0.0.0.0"), help="Bind IP address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=int(os.getenv("CHAT_PORT", "5000")), help="Listening TCP port (default: 5000)")
    parser.add_argument("--log-level", default=os.getenv("LOG_LEVEL", "INFO"), help="Logging level (default: INFO)")
    parser.add_argument("--log-file", default=os.getenv("CHAT_LOG_FILE", "docs/logs/server.log"), help="Path to server log file")
    args = parser.parse_args()

    logger = configure_logging(args.log_level, args.log_file)
    server = ChatServer(host=args.host, port=args.port, logger=logger)
    server.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutdown requested via Ctrl+C.")
    finally:
        server.stop()


if __name__ == "__main__":
    main()
