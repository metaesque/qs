"""Unsigned LEB128 varint length-delimited framing for .pbl and .pbl.gz files."""

import gzip
import os
from pathlib import Path
import tempfile
from typing import Any, BinaryIO, Dict, Iterator, List, Optional, Sequence, Tuple
import zlib


class FrameCodec:
    """Reads, writes, appends, and tail-recovers varint-framed binary files."""

    EXT_RAW = ".pbl"
    EXT_GZ = ".pbl.gz"
    MAX_VARINT_BYTES = 10
    MAX_FRAME_BYTES = 64 * 1024 * 1024
    DEFAULT_COMPRESS_LEVEL = 6

    @classmethod
    def isGzipPath(cls, path: str | Path) -> bool:
        """Return True when path ends with .gz or .pbl.gz."""
        return str(path).lower().endswith(".gz")

    @classmethod
    def encodeVarint(cls, value: int) -> bytes:
        """Encode a non-negative integer into unsigned LEB128 varint bytes."""
        if value < 0:
            raise ValueError(f"Frame length must be non-negative: {value}")
        uval = int(value)
        out = bytearray()
        while True:
            chunk = uval & 0x7F
            uval >>= 7
            if uval:
                out.append(chunk | 0x80)
            else:
                out.append(chunk)
                return bytes(out)

    @classmethod
    def decodeVarint(cls, buf: bytes, pos: int = 0) -> Tuple[int, int]:
        """Decode one unsigned LEB128 varint at pos; return (value, next_pos)."""
        result = 0
        shift = 0
        end = len(buf)
        consumed = 0
        while pos < end:
            bval = buf[pos]
            pos += 1
            consumed += 1
            result |= (bval & 0x7F) << shift
            if not (bval & 0x80):
                return result, pos
            shift += 7
            if consumed >= cls.MAX_VARINT_BYTES:
                raise ValueError("Malformed varint exceeds 10 bytes.")
        raise ValueError("Truncated varint header.")

    @classmethod
    def encodeFrame(cls, payload: bytes) -> bytes:
        """Prefix payload bytes with an unsigned LEB128 length varint."""
        if not isinstance(payload, (bytes, bytearray, memoryview)):
            raise TypeError("Frame payload must be bytes-like.")
        raw = bytes(payload)
        if len(raw) > cls.MAX_FRAME_BYTES:
            raise ValueError(f"Frame exceeds {cls.MAX_FRAME_BYTES} byte limit.")
        return cls.encodeVarint(len(raw)) + raw

    @classmethod
    def encodeFrames(cls, payloads: Sequence[bytes]) -> bytes:
        """Concatenate a sequence of varint length-delimited frames."""
        return b"".join(cls.encodeFrame(p) for p in payloads)

    @classmethod
    def _readStreamVarint(
        cls, stream: BinaryIO
    ) -> Tuple[Optional[int], int]:
        """Read one varint from stream; return (None, 0) on clean EOF."""
        result = 0
        shift = 0
        consumed = 0
        while True:
            byte_chunk = stream.read(1)
            if not byte_chunk:
                if consumed == 0:
                    return None, 0
                raise ValueError("Truncated varint header at EOF.")
            bval = byte_chunk[0]
            consumed += 1
            result |= (bval & 0x7F) << shift
            if not (bval & 0x80):
                return result, consumed
            shift += 7
            if consumed >= cls.MAX_VARINT_BYTES:
                raise ValueError("Malformed varint header exceeds 10 bytes.")

    @classmethod
    def _readExact(cls, stream: BinaryIO, length: int) -> bytes:
        """Read exactly length bytes from stream or raise ValueError on EOF."""
        if length == 0:
            return b""
        chunks: List[bytes] = []
        remaining = length
        while remaining > 0:
            part = stream.read(remaining)
            if not part:
                raise ValueError(
                    f"Truncated frame body: expected {length} B, missing {remaining} B."
                )
            chunks.append(part)
            remaining -= len(part)
        return b"".join(chunks)

    @classmethod
    def iterStream(
        cls,
        stream: BinaryIO,
        recover_tail: bool = False,
        stats_out: Optional[Dict[str, Any]] = None,
    ) -> Iterator[bytes]:
        """Yield framed payloads from stream with optional tail recovery."""
        valid_bytes = 0
        frame_count = 0
        truncated = False
        tail_error = ""
        try:
            while True:
                try:
                    length, v_len = cls._readStreamVarint(stream)
                except (ValueError, EOFError, zlib.error, OSError) as exc:
                    if not recover_tail:
                        raise ValueError(str(exc)) from exc
                    truncated, tail_error = True, str(exc)
                    break
                if length is None:
                    break
                if length > cls.MAX_FRAME_BYTES:
                    msg = f"Frame length {length} exceeds {cls.MAX_FRAME_BYTES} B."
                    if not recover_tail:
                        raise ValueError(msg)
                    truncated, tail_error = True, msg
                    break
                try:
                    payload = cls._readExact(stream, length)
                except (ValueError, EOFError, zlib.error, OSError) as exc:
                    if not recover_tail:
                        raise ValueError(str(exc)) from exc
                    truncated, tail_error = True, str(exc)
                    break
                valid_bytes += v_len + length
                frame_count += 1
                yield payload
        finally:
            if stats_out is not None:
                stats_out["frame_count"] = frame_count
                stats_out["valid_bytes"] = valid_bytes
                stats_out["truncated_tail"] = truncated
                stats_out["tail_error"] = tail_error

    @classmethod
    def readFrames(
        cls, path: str | Path, recover_tail: bool = False
    ) -> Tuple[List[bytes], Dict[str, Any]]:
        """Read all varint-framed payloads from a .pbl or .pbl.gz file."""
        target = Path(path)
        compressed = cls.isGzipPath(target)
        file_bytes = target.stat().st_size if target.is_file() else 0
        stats: Dict[str, Any] = {
            "path": str(target),
            "compressed": compressed,
            "file_bytes": file_bytes,
            "valid_bytes": 0,
            "frame_count": 0,
            "truncated_tail": False,
            "tail_error": "",
        }
        if not target.is_file() or file_bytes == 0:
            return [], stats
        frames: List[bytes] = []
        try:
            opener = gzip.open if compressed else open
            with opener(target, "rb") as fh:
                for frame in cls.iterStream(fh, recover_tail=recover_tail, stats_out=stats):
                    frames.append(frame)
        except (EOFError, zlib.error, OSError) as exc:
            if not recover_tail:
                raise ValueError(f"Corrupt frame stream in {target.name}: {exc}") from exc
            stats["truncated_tail"] = True
            stats["tail_error"] = str(exc)
        return frames, stats

    @staticmethod
    def _writeBytesAtomic(target: Path, data: bytes) -> None:
        """Atomically write raw bytes to target via same-directory temp file."""
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp"
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, target)
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink()
            raise

    @classmethod
    def writeFrames(
        cls,
        path: str | Path,
        payloads: Sequence[bytes],
        compress: Optional[bool] = None,
        compress_level: int = DEFAULT_COMPRESS_LEVEL,
    ) -> Dict[str, Any]:
        """Atomically write varint-framed payloads to .pbl or .pbl.gz."""
        target = Path(path)
        use_gz = cls.isGzipPath(target) if compress is None else bool(compress)
        raw_blob = cls.encodeFrames(payloads)
        disk_blob = (
            gzip.compress(raw_blob, compresslevel=compress_level)
            if use_gz
            else raw_blob
        )
        cls._writeBytesAtomic(target, disk_blob)
        return {
            "path": str(target),
            "compressed": use_gz,
            "frame_count": len(payloads),
            "raw_bytes": len(raw_blob),
            "file_bytes": len(disk_blob),
        }

    @classmethod
    def appendFrames(
        cls,
        path: str | Path,
        payloads: Sequence[bytes],
        compress: Optional[bool] = None,
        compress_level: int = DEFAULT_COMPRESS_LEVEL,
    ) -> Dict[str, Any]:
        """Append framed payloads to .pbl or as a new RFC 1952 gzip member."""
        target = Path(path)
        use_gz = cls.isGzipPath(target) if compress is None else bool(compress)
        if not payloads:
            cur_sz = target.stat().st_size if target.is_file() else 0
            return {
                "path": str(target),
                "compressed": use_gz,
                "frame_count": 0,
                "raw_bytes": 0,
                "bytes_appended": 0,
                "file_bytes": cur_sz,
            }
        raw_blob = cls.encodeFrames(payloads)
        disk_chunk = (
            gzip.compress(raw_blob, compresslevel=compress_level)
            if use_gz
            else raw_blob
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "ab") as fh:
            fh.write(disk_chunk)
            fh.flush()
            os.fsync(fh.fileno())
        return {
            "path": str(target),
            "compressed": use_gz,
            "frame_count": len(payloads),
            "raw_bytes": len(raw_blob),
            "bytes_appended": len(disk_chunk),
            "file_bytes": target.stat().st_size,
        }

    @classmethod
    def recoverTail(
        cls, path: str | Path, compress_level: int = DEFAULT_COMPRESS_LEVEL
    ) -> Dict[str, Any]:
        """Rewrite a truncated .pbl or .pbl.gz file preserving all valid frames."""
        target = Path(path)
        orig_bytes = target.stat().st_size if target.is_file() else 0
        frames, stats = cls.readFrames(target, recover_tail=True)
        if not stats["truncated_tail"]:
            return {
                "path": str(target),
                "recovered": False,
                "frame_count": len(frames),
                "orig_bytes": orig_bytes,
                "new_bytes": orig_bytes,
                "dropped_bytes": 0,
                "tail_error": "",
            }
        written = cls.writeFrames(
            target, frames, compress=stats["compressed"], compress_level=compress_level
        )
        new_bytes = int(written["file_bytes"])
        return {
            "path": str(target),
            "recovered": True,
            "frame_count": len(frames),
            "orig_bytes": orig_bytes,
            "new_bytes": new_bytes,
            "dropped_bytes": max(0, orig_bytes - new_bytes),
            "tail_error": stats["tail_error"],
        }
