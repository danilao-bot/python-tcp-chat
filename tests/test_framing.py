"""
test_framing.py - Unit tests for TCP message framing and input validation.

Verifies that FrameBuffer reconstructs messages split across multiple TCP
reads, separates multiple messages combined in one read, and handles malformed
frames without crashing.
"""

from __future__ import annotations

import unittest

from src.protocol import (
    FrameBuffer,
    encode_message,
    validate_group_name,
    validate_text,
    validate_username,
)


class TestFraming(unittest.TestCase):
    def test_split_across_multiple_reads(self) -> None:
        buf = FrameBuffer()
        raw = encode_message({"type": "group_msg", "group": "general", "text": "hello world"})

        # Feed 3 bytes at a time to simulate fragmented TCP segments
        parsed = []
        for idx in range(0, len(raw), 3):
            parsed.extend(buf.feed(raw[idx : idx + 3]))

        self.assertEqual(len(parsed), 1)
        msg, err = parsed[0]
        self.assertIsNone(err)
        self.assertEqual(msg, {"type": "group_msg", "group": "general", "text": "hello world"})
        self.assertEqual(buf.pending_bytes, 0)

    def test_combined_in_single_read(self) -> None:
        buf = FrameBuffer()
        m1 = encode_message({"type": "register", "username": "alice"})
        m2 = encode_message({"type": "group_msg", "group": "general", "text": "first"})
        m3 = encode_message({"type": "dm", "targets": ["bob", "charlie"], "text": "second"})

        parsed = buf.feed(m1 + m2 + m3)
        self.assertEqual(len(parsed), 3)
        self.assertEqual([m["type"] for m, _ in parsed], ["register", "group_msg", "dm"])
        self.assertEqual(buf.pending_bytes, 0)

    def test_malformed_frames_and_recovery(self) -> None:
        buf = FrameBuffer()
        bad_json = b"{not valid json}\n"
        bad_utf8 = b"\xff\xfe\xfd\n"
        missing_type = b'{"hello":"world"}\n'
        valid = encode_message({"type": "list"})

        parsed = buf.feed(bad_json + bad_utf8 + missing_type + valid)
        self.assertEqual(len(parsed), 4)
        self.assertIsNone(parsed[0][0])
        self.assertIsNotNone(parsed[0][1])
        self.assertIsNone(parsed[1][0])
        self.assertIsNotNone(parsed[1][1])
        self.assertIsNone(parsed[2][0])
        self.assertIsNotNone(parsed[2][1])
        self.assertEqual(parsed[3][0], {"type": "list"})
        self.assertIsNone(parsed[3][1])

    def test_oversized_frame_rejected(self) -> None:
        buf = FrameBuffer(max_bytes=32)
        parsed = buf.feed(b"x" * 40)
        self.assertEqual(len(parsed), 1)
        self.assertIsNone(parsed[0][0])
        self.assertIn("exceeds maximum", parsed[0][1] or "")

    def test_validation_helpers(self) -> None:
        self.assertTrue(validate_username("alice_01")[0])
        self.assertFalse(validate_username("a")[0])
        self.assertFalse(validate_username("bad name")[0])

        self.assertTrue(validate_group_name("Team-A")[0])
        self.assertEqual(validate_group_name("Team-A")[1], "team-a")
        self.assertFalse(validate_group_name("bad group!")[0])

        self.assertTrue(validate_text("  hello  ")[0])
        self.assertFalse(validate_text("   ")[0])


if __name__ == "__main__":
    unittest.main()
