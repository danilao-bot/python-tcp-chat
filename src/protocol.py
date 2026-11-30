"""
protocol.py - Newline-delimited JSON framing and input validation for TCP chat.

TCP provides an ordered byte stream without message boundaries. This module
encodes each message as a single UTF-8 JSON line terminated by '\n' and uses
FrameBuffer to reconstruct complete messages across split or combined reads.
"""

from __future__ import annotations

import json
import re
from typing import Any

MAX_FRAME_BYTES = 6 * 1024 * 1024  # 6 MB to accommodate base64 voice notes
MAX_TEXT_LENGTH = 2000
USERNAME_RE = re.compile(r"^[A-Za-z0-9_-]{2,20}$")
GROUP_RE = re.compile(r"^[A-Za-z0-9_-]{2,24}$")


def encode_message(payload: dict[str, Any]) -> bytes:
    """Serialize a dictionary into a newline-delimited UTF-8 JSON frame."""
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    return (raw + "\n").encode("utf-8")


def validate_username(username: Any) -> tuple[bool, str]:
    """Validate that a username is 2-20 chars of letters, digits, '_' or '-'."""
    if not isinstance(username, str):
        return False, "Username must be a string."
    cleaned = username.strip()
    if not USERNAME_RE.match(cleaned):
        return False, "Username must be 2-20 characters (letters, digits, '_' or '-')."
    return True, cleaned


def validate_group_name(group: Any) -> tuple[bool, str]:
    """Validate that a group name is 2-24 chars of letters, digits, '_' or '-'."""
    if not isinstance(group, str):
        return False, "Group name must be a string."
    cleaned = group.strip().lower()
    if not GROUP_RE.match(cleaned):
        return False, "Group name must be 2-24 characters (letters, digits, '_' or '-')."
    return True, cleaned


def validate_text(text: Any) -> tuple[bool, str]:
    """Validate that a chat message is a non-empty string within length limits."""
    if not isinstance(text, str):
        return False, "Message text must be a string."
    cleaned = text.strip()
    if not cleaned:
        return False, "Message cannot be empty."
    if len(cleaned) > MAX_TEXT_LENGTH:
        return False, f"Message exceeds {MAX_TEXT_LENGTH} characters."
    return True, cleaned


MAX_VOICE_NOTE_BYTES = 5 * 1024 * 1024  # 5 MB base64-encoded audio limit


def validate_voice_note(audio_b64: Any) -> tuple[bool, str]:
    """Validate a base64-encoded voice note payload."""
    if not isinstance(audio_b64, str):
        return False, "Voice note audio must be a base64 string."
    if not audio_b64:
        return False, "Voice note audio cannot be empty."
    if len(audio_b64) > MAX_VOICE_NOTE_BYTES:
        return False, f"Voice note exceeds maximum size of {MAX_VOICE_NOTE_BYTES // (1024*1024)} MB."
    return True, audio_b64


class FrameBuffer:
    """
    Incremental byte-stream buffer that extracts newline-delimited JSON frames.

    Handles partial frames split across multiple recv() calls as well as
    multiple frames arriving together in a single recv() call.
    """

    def __init__(self, max_bytes: int = MAX_FRAME_BYTES) -> None:
        self._buffer = bytearray()
        self._max_bytes = max_bytes
        self._discard_until_newline = False

    def feed(self, chunk: bytes) -> list[tuple[dict[str, Any] | None, str | None]]:
        """
        Append raw bytes from a TCP socket and return parsed (message, error) pairs.

        Each complete '\n'-terminated line produces one tuple:
        - (dict, None) on valid JSON object with a string 'type' field
        - (None, error_message) on malformed UTF-8, invalid JSON, or invalid frame
        """
        results: list[tuple[dict[str, Any] | None, str | None]] = []
        if not chunk:
            return results

        self._buffer.extend(chunk)

        while True:
            newline_idx = self._buffer.find(b"\n")
            if newline_idx == -1:
                if len(self._buffer) > self._max_bytes:
                    self._buffer.clear()
                    if not self._discard_until_newline:
                        self._discard_until_newline = True
                        results.append((None, f"Frame exceeds maximum size of {self._max_bytes} bytes."))
                break

            if self._discard_until_newline:
                del self._buffer[: newline_idx + 1]
                self._discard_until_newline = False
                continue

            line_bytes = bytes(self._buffer[:newline_idx])
            del self._buffer[: newline_idx + 1]

            if len(line_bytes) > self._max_bytes:
                results.append((None, f"Frame exceeds maximum size of {self._max_bytes} bytes."))
                continue

            line_bytes = line_bytes.rstrip(b"\r")
            if not line_bytes:
                continue

            msg, err = self._parse_line(line_bytes)
            results.append((msg, err))

        return results

    @staticmethod
    def _parse_line(line_bytes: bytes) -> tuple[dict[str, Any] | None, str | None]:
        try:
            text = line_bytes.decode("utf-8")
        except UnicodeDecodeError:
            return None, "Invalid UTF-8 encoding in frame."

        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            return None, f"Malformed JSON: {exc.msg}."

        if not isinstance(data, dict) or not isinstance(data.get("type"), str):
            return None, "Frame must be a JSON object with a string 'type' field."

        return data, None

    @property
    def pending_bytes(self) -> int:
        """Return number of incomplete bytes currently buffered."""
        return len(self._buffer)
