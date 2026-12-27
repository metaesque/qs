#!/usr/bin/env python3
"""Unit tests for mxy.qs.proto.FrameCodec varint framing and tail recovery."""

from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import proto  # noqa: E402  # FrameCodec


class TestFrameCodec(unittest.TestCase):
    """Verify LEB128 varint framing, multi-member gzip appends, and recovery."""

    def test_isGzipPath(self) -> None:
        """Verify .pbl.gz and .gz paths are detected as compressed."""
        codec = proto.FrameCodec
        self.assertTrue(codec.isGzipPath("days/2026/2026-12-18.pbl.gz"))
        self.assertFalse(codec.isGzipPath("days/2026/2026-12-18.pbl"))

    def test_encodeVarint(self) -> None:
        """Verify unsigned LEB128 varint encoding and negative rejection."""
        codec = proto.FrameCodec
        for val in (0, 1, 127, 128, 300, 16384, 1_000_000):
            raw = codec.encodeVarint(val)
            decoded, next_pos = codec.decodeVarint(raw, 0)
            self.assertEqual(decoded, val)
            self.assertEqual(next_pos, len(raw))
        with self.assertRaises(ValueError):
            codec.encodeVarint(-1)

    def test_decodeVarint(self) -> None:
        """Verify decodeVarint rejects truncated and oversized varints."""
        codec = proto.FrameCodec
        with self.assertRaises(ValueError):
            codec.decodeVarint(b"\x80\x80")
        with self.assertRaises(ValueError):
            codec.decodeVarint(b"\x80" * 11)

    def test_encodeFrame(self) -> None:
        """Verify encodeFrame prefixes payload length accurately."""
        codec = proto.FrameCodec
        framed = codec.encodeFrame(b"hello")
        self.assertEqual(framed, b"\x05hello")
        self.assertEqual(codec.encodeFrames([b"a", b"bc"]), b"\x01a\x02bc")

    def test_writeFrames(self) -> None:
        """Verify atomic writeFrames and readFrames across .pbl and .pbl.gz."""
        codec = proto.FrameCodec
        payloads = [b"", b"alpha", b"beta" * 20]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for fname in ("events.pbl", "events.pbl.gz"):
                fp = root / fname
                res = codec.writeFrames(fp, payloads)
                self.assertEqual(res["frame_count"], 3)
                loaded, stats = codec.readFrames(fp)
                self.assertEqual(loaded, payloads)
                self.assertFalse(stats["truncated_tail"])
                self.assertEqual(stats["frame_count"], 3)

    def test_appendFrames(self) -> None:
        """Verify appendFrames supports multi-member RFC 1952 .pbl.gz appends."""
        codec = proto.FrameCodec
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for fname in ("stream.pbl", "stream.pbl.gz"):
                fp = root / fname
                codec.appendFrames(fp, [b"one", b"two"])
                codec.appendFrames(fp, [b"three"])
                codec.appendFrames(fp, [])
                loaded, stats = codec.readFrames(fp)
                self.assertEqual(loaded, [b"one", b"two", b"three"])
                self.assertFalse(stats["truncated_tail"])

    def test_readFrames_truncated(self) -> None:
        """Verify strict error vs crash-safe recovery on truncated raw tail."""
        codec = proto.FrameCodec
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp).resolve() / "cut.pbl"
            codec.writeFrames(fp, [b"frame1", b"frame2"])
            with open(fp, "ab") as fh:
                fh.write(b"\x10partial")
            with self.assertRaises(ValueError):
                codec.readFrames(fp, recover_tail=False)
            frames, stats = codec.readFrames(fp, recover_tail=True)
            self.assertEqual(frames, [b"frame1", b"frame2"])
            self.assertTrue(stats["truncated_tail"])
            self.assertTrue("Truncated" in stats["tail_error"])

    def test_recoverTail(self) -> None:
        """Verify recoverTail rewrites truncated .pbl and .pbl.gz cleanly."""
        codec = proto.FrameCodec
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            raw_p = root / "cut.pbl"
            codec.writeFrames(raw_p, [b"good1", b"good2"])
            with open(raw_p, "ab") as fh:
                fh.write(b"\x85")
            rec_raw = codec.recoverTail(raw_p)
            self.assertTrue(rec_raw["recovered"])
            self.assertEqual(rec_raw["frame_count"], 2)
            self.assertEqual(rec_raw["dropped_bytes"], 1)
            self.assertEqual(codec.readFrames(raw_p)[0], [b"good1", b"good2"])

            gz_p = root / "cut.pbl.gz"
            codec.appendFrames(gz_p, [b"m1", b"m2"])
            codec.appendFrames(gz_p, [b"m3"])
            gz_bytes = gz_p.read_bytes()
            gz_p.write_bytes(gz_bytes[:-4])
            rec_gz = codec.recoverTail(gz_p)
            self.assertTrue(rec_gz["recovered"])
            self.assertGreaterEqual(rec_gz["frame_count"], 2)
            loaded, stats = codec.readFrames(gz_p)
            self.assertFalse(stats["truncated_tail"])
            self.assertEqual(loaded[:2], [b"m1", b"m2"])


if __name__ == "__main__":
    unittest.main()
