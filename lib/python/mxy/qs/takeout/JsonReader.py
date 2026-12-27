"""O(1)-RAM streaming MyActivity.json reader using quote-aware brace framing."""

import io
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterator, TextIO, Tuple

from .ActivityCell import ActivityCell
from .ProgressReporter import ProgressReporter


class JsonReader:
    """Streams multi-hundred-MB MyActivity.json exports without json.load."""

    JSON_FILENAME = "MyActivity.json"
    DEFAULT_CHUNK_CHARS = 262144

    _WS_COMMA_RE = re.compile(r"[\s,]+")
    _IN_STR_RUN_RE = re.compile(r'[^"\\]+')
    _OUT_STR_RUN_RE = re.compile(r'[^{}"]+')

    @classmethod
    def _scanObjEnd(
        cls,
        buf: str,
        pos: int,
        depth: int,
        in_string: bool,
        escape: bool,
    ) -> Tuple[int, int, bool, bool]:
        """Advance quote-aware brace state from pos until depth hits 0."""
        n = len(buf)
        while pos < n and depth > 0:
            if in_string:
                if escape:
                    escape = False
                    pos += 1
                    continue
                m_run = cls._IN_STR_RUN_RE.match(buf, pos)
                if m_run is not None:
                    pos = m_run.end()
                    if pos >= n:
                        break
                ch = buf[pos]
                if ch == "\\":
                    escape = True
                elif ch == '"':
                    in_string = False
                pos += 1
            else:
                m_out = cls._OUT_STR_RUN_RE.match(buf, pos)
                if m_out is not None:
                    pos = m_out.end()
                    if pos >= n:
                        break
                ch = buf[pos]
                if ch == '"':
                    in_string = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                pos += 1
        return pos, depth, in_string, escape

    @classmethod
    def _decodeObj(
        cls, decoder: json.JSONDecoder, raw_obj: str, cell_idx: int
    ) -> Any:
        """Decode one framed JSON object via raw_decode into ActivityCell."""
        parsed, end_idx = decoder.raw_decode(raw_obj, 0)
        if end_idx != len(raw_obj) or not isinstance(parsed, dict):
            raise ValueError(f"Malformed JSON object at index {cell_idx}.")
        return ActivityCell.fromJsonItem(parsed, cell_index=cell_idx)

    @classmethod
    def _consumeOpen(cls, buf: str, pos: int) -> Tuple[str, int, bool]:
        """Consume leading whitespace and opening '[' from stream buffer."""
        stripped_lead = buf[pos : ].lstrip()
        if not stripped_lead:
            return "", 0, False
        if stripped_lead[0] != "[":
            raise ValueError(
                f"Expected top-level '[' in MyActivity.json, got {stripped_lead[0]!r}."
            )
        return stripped_lead[1 : ], 0, True

    @classmethod
    def _drainBuffer(
        cls,
        state: Dict[str, Any],
        decoder: json.JSONDecoder,
        rep: Any,
        stage_label: str,
    ) -> Iterator[Any]:
        """Yield framed ActivityCell items from mutable stream state."""
        while state["pos"] < len(state["buf"]):
            if state["closed"]:
                if state["buf"][state["pos"] : ].strip():
                    raise ValueError(
                        "Unexpected trailing data after MyActivity.json array."
                    )
                state["buf"], state["pos"] = "", 0
                break

            if not state["opened"]:
                buf, pos, opened = cls._consumeOpen(state["buf"], state["pos"])
                state["buf"], state["pos"], state["opened"] = buf, pos, opened
                if not opened:
                    break
                continue

            if state["depth"] == 0:
                m_sep = cls._WS_COMMA_RE.match(state["buf"], state["pos"])
                if m_sep is not None:
                    state["pos"] = m_sep.end()
                if state["pos"] >= len(state["buf"]):
                    state["buf"], state["pos"] = "", 0
                    break
                ch = state["buf"][state["pos"]]
                if ch == "]":
                    state["closed"] = True
                    state["pos"] += 1
                    continue
                if ch != "{":
                    raise ValueError(
                        f"Expected '{{' or ']' in MyActivity.json at cell {state['idx']}, got {ch!r}."
                    )
                state["buf"] = state["buf"][state["pos"] : ]
                state["pos"], state["depth"] = 1, 1
                state["in_str"], state["esc"] = False, False

            pos, depth, in_str, esc = cls._scanObjEnd(
                state["buf"],
                state["pos"],
                state["depth"],
                state["in_str"],
                state["esc"],
            )
            state["pos"], state["depth"] = pos, depth
            state["in_str"], state["esc"] = in_str, esc
            if depth == 0:
                raw_obj = state["buf"][ : pos]
                state["buf"], state["pos"] = state["buf"][pos : ], 0
                cell = cls._decodeObj(decoder, raw_obj, state["idx"])
                state["idx"] += 1
                if rep is not None:
                    rep.recordEntry(stage=stage_label)
                yield cell

    @classmethod
    def iterStream(
        cls,
        stream: TextIO,
        chunk_chars: int = DEFAULT_CHUNK_CHARS,
        progress: Any = None,
        stage_label: str = "MyActivity.json",
    ) -> Iterator[Any]:
        """Yield ActivityCell records from a UTF-8 stream in O(1) RAM."""
        step = max(1, int(chunk_chars))
        rep = ProgressReporter.coerce(progress)
        if rep is not None and rep.scanned_entries > 0:
            rep.reset(stage=stage_label)
        decoder = json.JSONDecoder()
        state: Dict[str, Any] = {
            "buf": "",
            "pos": 0,
            "opened": False,
            "closed": False,
            "depth": 0,
            "in_str": False,
            "esc": False,
            "idx": 0,
        }
        first_chunk = True

        while True:
            chunk = stream.read(step)
            if not chunk:
                break
            if first_chunk:
                if chunk.startswith("\ufeff"):
                    chunk = chunk[1 : ]
                first_chunk = False
                if not chunk:
                    continue
            state["buf"] += chunk
            yield from cls._drainBuffer(state, decoder, rep, stage_label)

        if not state["opened"]:
            raise ValueError(
                "Empty or missing top-level array in MyActivity.json."
            )
        if state["depth"] > 0 or state["in_str"] or not state["closed"]:
            raise ValueError(
                "Truncated or unclosed top-level array in MyActivity.json."
            )
        if rep is not None:
            rep.finish(stage=stage_label)

    @classmethod
    def iterFile(
        cls,
        json_path: str | Path,
        chunk_chars: int = DEFAULT_CHUNK_CHARS,
        progress: Any = None,
    ) -> Iterator[Any]:
        """Stream MyActivity.json from disk in O(1) RAM."""
        path = Path(json_path)
        if not path.is_file():
            raise FileNotFoundError(f"MyActivity.json not found: {path}")
        with path.open("r", encoding="utf-8") as fh:
            yield from cls.iterStream(
                fh,
                chunk_chars=chunk_chars,
                progress=progress,
                stage_label=path.name,
            )

    @classmethod
    def iterText(
        cls,
        json_text: str,
        chunk_chars: int = DEFAULT_CHUNK_CHARS,
        progress: Any = None,
    ) -> Iterator[Any]:
        """Yield ActivityCell records from an in-memory JSON array string."""
        with io.StringIO(str(json_text or "")) as buf_io:
            yield from cls.iterStream(
                buf_io,
                chunk_chars=chunk_chars,
                progress=progress,
            )


for _jr_alias, _jr_target in (
    ("iter_json_stream", "iterStream"),
    ("iter_json_file", "iterFile"),
    ("iter_json_text", "iterText"),
    ("_scan_object_end", "_scanObjEnd"),
    ("_decode_framed_object", "_decodeObj"),
    ("_consume_array_open", "_consumeOpen"),
):
    setattr(JsonReader, _jr_alias, getattr(JsonReader, _jr_target))
