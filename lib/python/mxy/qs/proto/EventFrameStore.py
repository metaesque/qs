"""High-level Tier-2 varint Protobuf event store and JSONL converter."""

import json
from pathlib import Path
import time
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence

from .EventSchema import EventSchema
from .FrameCodec import FrameCodec
from mxy.core import workspace  # AtomicFileWriter


class EventFrameStore:
    """Persists, streams, verifies, and converts QsEvent .pbl/.pbl.gz files."""

    @classmethod
    def _encodeRecords(
        cls,
        events: Sequence[Mapping[str, Any]],
        stream: str = "",
        account: str = "",
        use_pure: bool = False,
    ) -> List[bytes]:
        """Normalize and serialize a sequence of event or day-record dicts."""
        encoded: List[bytes] = []
        for item in events:
            canon = EventSchema.fromDayRecord(item, stream=stream, account=account)
            encoded.append(EventSchema.encodeEvent(canon, use_pure=use_pure))
        return encoded

    @classmethod
    def writeEvents(
        cls,
        path: str | Path,
        events: Sequence[Mapping[str, Any]],
        stream: str = "",
        account: str = "",
        compress: Optional[bool] = None,
        use_pure: bool = False,
    ) -> Dict[str, Any]:
        """Atomically write QsEvent records to a .pbl or .pbl.gz frame file."""
        payloads = cls._encodeRecords(
            events, stream=stream, account=account, use_pure=use_pure
        )
        return FrameCodec.writeFrames(path, payloads, compress=compress)

    @classmethod
    def appendEvents(
        cls,
        path: str | Path,
        events: Sequence[Mapping[str, Any]],
        stream: str = "",
        account: str = "",
        compress: Optional[bool] = None,
        use_pure: bool = False,
    ) -> Dict[str, Any]:
        """Append QsEvent frames to an existing or new .pbl/.pbl.gz file."""
        payloads = cls._encodeRecords(
            events, stream=stream, account=account, use_pure=use_pure
        )
        return FrameCodec.appendFrames(path, payloads, compress=compress)

    @classmethod
    def iterEvents(
        cls,
        path: str | Path,
        recover_tail: bool = False,
        use_pure: bool = False,
        as_day_record: bool = False,
    ) -> Iterator[Dict[str, Any]]:
        """Stream decoded QsEvent or Tier-2 day-record dicts from path."""
        frames, _ = FrameCodec.readFrames(path, recover_tail=recover_tail)
        for idx, payload in enumerate(frames):
            try:
                ev = EventSchema.decodeEvent(payload, use_pure=use_pure)
            except ValueError:
                if recover_tail and idx == len(frames) - 1:
                    break
                raise
            yield EventSchema.toDayRecord(ev) if as_day_record else ev

    @classmethod
    def readEvents(
        cls,
        path: str | Path,
        recover_tail: bool = False,
        use_pure: bool = False,
        as_day_record: bool = False,
    ) -> List[Dict[str, Any]]:
        """Load all decoded QsEvent or day-record dicts from a frame file."""
        return list(
            cls.iterEvents(
                path,
                recover_tail=recover_tail,
                use_pure=use_pure,
                as_day_record=as_day_record,
            )
        )

    @classmethod
    def verifyFile(
        cls,
        path: str | Path,
        recover_tail: bool = False,
        use_pure: bool = False,
    ) -> Dict[str, Any]:
        """Verify framing and protobuf decoding of a .pbl or .pbl.gz file."""
        target = Path(path)
        if not target.is_file():
            return {
                "path": str(target),
                "ok": False,
                "compressed": FrameCodec.isGzipPath(target),
                "file_bytes": 0,
                "valid_bytes": 0,
                "frame_count": 0,
                "decode_errors": 0,
                "truncated_tail": False,
                "recovered": False,
                "tail_error": "File does not exist.",
            }
        frames, stats = FrameCodec.readFrames(target, recover_tail=True)
        decode_errors = 0
        first_err = str(stats.get("tail_error") or "")
        for idx, payload in enumerate(frames):
            try:
                EventSchema.decodeEvent(payload, use_pure=use_pure)
            except ValueError as exc:
                decode_errors += 1
                if not first_err:
                    first_err = f"Frame {idx}: {exc}"
        recovered = False
        if recover_tail and stats["truncated_tail"] and decode_errors == 0:
            rec = FrameCodec.recoverTail(target)
            recovered = bool(rec["recovered"])
            stats["file_bytes"] = rec["new_bytes"]
        ok = (
            decode_errors == 0
            and (not stats["truncated_tail"] or recovered)
        )
        return {
            "path": str(target),
            "ok": ok,
            "compressed": stats["compressed"],
            "file_bytes": stats["file_bytes"],
            "valid_bytes": stats["valid_bytes"],
            "frame_count": len(frames),
            "decode_errors": decode_errors,
            "truncated_tail": bool(stats["truncated_tail"]),
            "recovered": recovered,
            "tail_error": first_err,
        }

    @classmethod
    def convertJsonl(
        cls,
        jsonl_path: str | Path,
        out_path: str | Path,
        stream: str = "",
        account: str = "",
        compress: Optional[bool] = None,
        use_pure: bool = False,
    ) -> Dict[str, Any]:
        """Compile a JSONL file to .pbl or .pbl.gz and return size/speed stats."""
        src = Path(jsonl_path)
        dst = Path(out_path)
        t0 = time.perf_counter()
        jsonl_bytes = src.stat().st_size
        payloads: List[bytes] = []
        with open(src, "r", encoding="utf-8") as fh:
            for line_no, raw_line in enumerate(fh, start=1):
                stripped = raw_line.strip()
                if not stripped:
                    continue
                try:
                    parsed = json.loads(stripped)
                except ValueError as exc:
                    raise ValueError(
                        f"Invalid JSON on {src.name}:{line_no}: {exc}"
                    ) from exc
                canon = EventSchema.fromDayRecord(
                    parsed, stream=stream, account=account
                )
                payloads.append(EventSchema.encodeEvent(canon, use_pure=use_pure))
        written = FrameCodec.writeFrames(dst, payloads, compress=compress)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        proto_bytes = int(written["file_bytes"])
        ratio = (jsonl_bytes / proto_bytes) if proto_bytes > 0 else 0.0
        savings_pct = (
            ((jsonl_bytes - proto_bytes) / jsonl_bytes) * 100.0
            if jsonl_bytes > 0
            else 0.0
        )
        rate = (len(payloads) / (elapsed_ms / 1000.0)) if elapsed_ms > 0 else 0.0
        return {
            "jsonl_path": str(src),
            "out_path": str(dst),
            "compressed": bool(written["compressed"]),
            "event_count": len(payloads),
            "jsonl_bytes": jsonl_bytes,
            "raw_proto_bytes": int(written["raw_bytes"]),
            "proto_bytes": proto_bytes,
            "ratio": round(ratio, 2),
            "savings_pct": round(savings_pct, 1),
            "elapsed_ms": round(elapsed_ms, 2),
            "events_per_sec": round(rate, 1),
        }

    @classmethod
    def exportJsonl(
        cls,
        pb_path: str | Path,
        out_path: Optional[str | Path] = None,
        recover_tail: bool = False,
        as_day_record: bool = False,
        use_pure: bool = False,
    ) -> Dict[str, Any]:
        """Export a .pbl or .pbl.gz frame file back to JSONL text or disk."""
        src = Path(pb_path)
        t0 = time.perf_counter()
        lines = [
            json.dumps(ev, ensure_ascii=False, separators=(",", ":"))
            for ev in cls.iterEvents(
                src,
                recover_tail=recover_tail,
                use_pure=use_pure,
                as_day_record=as_day_record,
            )
        ]
        body = ("\n".join(lines) + "\n") if lines else ""
        if out_path is not None:
            workspace.AtomicFileWriter.write_text_atomic(Path(out_path), body)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "pb_path": str(src),
            "out_path": str(out_path) if out_path is not None else "",
            "event_count": len(lines),
            "bytes_written": len(body.encode("utf-8")),
            "elapsed_ms": round(elapsed_ms, 2),
        }
