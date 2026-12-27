"""Pure-Python proto3 wire and textproto codec for 25-field QsEvent."""

import json
import re
import struct
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple


class EventWireCodec:
    """Encodes and decodes QsEvent proto3 wire bytes and textproto."""

    DEFAULT_PRIVACY = "private"
    TAGS_FIELD = 14
    METRICS_FIELD = 15
    ATTRS_FIELD = 16
    VALUES_FIELD = 20

    STR_FIELDS: Tuple[Tuple[int, str], ...] = (
        (1, "event_id"),
        (2, "stream"),
        (3, "event_kind"),
        (4, "account"),
        (5, "actor"),
        (8, "entity_ref"),
        (10, "privacy_tier"),
        (11, "date_ymd"),
        (12, "title"),
        (13, "text_body"),
        (17, "payload_json"),
        (19, "subaccount"),
        (21, "src"),
        (22, "src2"),
        (23, "dest"),
        (24, "dest2"),
        (25, "url"),
    )
    INT_FIELDS: Tuple[Tuple[int, str, bool], ...] = (
        (6, "start_epoch_ms", True),
        (7, "end_epoch_ms", True),
        (9, "significance", False),
        (18, "duration_sec", True),
    )
    STR_BY_NUM: Dict[int, str] = dict(STR_FIELDS)
    INT_BY_NUM: Dict[int, Tuple[str, bool]] = {
        n: (k, w) for n, k, w in INT_FIELDS
    }
    _LINE_KV_RE = re.compile(r"^([a-z0-9_]+)\s*:\s*(.+)$")
    _MAP_OPEN_RE = re.compile(r"^(metrics|attrs)\s*\{(.*)$")

    @classmethod
    def _defaultNormalize(cls, raw: Mapping[str, Any]) -> Dict[str, Any]:
        """Coerce raw mapping into a 25-field QsEvent dictionary."""
        ev: Dict[str, Any] = {
            fname: str(raw.get(fname) or "") for _, fname in cls.STR_FIELDS
        }
        if not ev["privacy_tier"]:
            ev["privacy_tier"] = cls.DEFAULT_PRIVACY
        for _, fname, is64 in cls.INT_FIELDS:
            val = raw.get(fname)
            if val is None or val == "":
                iv = 0
            else:
                iv = int(round(float(val))) if isinstance(val, float) else int(val)
            lo = -(1 << 63) if is64 else -(1 << 31)
            hi = (1 << 63) - 1 if is64 else (1 << 31) - 1
            ev[fname] = max(lo, min(hi, iv))
        ev["tags"] = [str(t) for t in (raw.get("tags") or ())]
        raw_metrics = raw.get("metrics") or {}
        ev["metrics"] = {
            str(k): float(v)
            for k, v in sorted(raw_metrics.items(), key=lambda p: str(p[0]))
        }
        raw_attrs = raw.get("attrs") or {}
        ev["attrs"] = {
            str(k): str(v)
            for k, v in sorted(raw_attrs.items(), key=lambda p: str(p[0]))
        }
        ev["values"] = [float(v) for v in (raw.get("values") or ())]
        return ev

    @staticmethod
    def encodeVarint(value: int) -> bytes:
        """Encode signed or unsigned integer into proto3 LEB128 varint."""
        uval = value & 0xFFFFFFFFFFFFFFFF
        out = bytearray()
        while True:
            chunk = uval & 0x7F
            uval >>= 7
            if uval:
                out.append(chunk | 0x80)
            else:
                out.append(chunk)
                return bytes(out)

    @staticmethod
    def decodeVarint(buf: bytes, pos: int) -> Tuple[int, int]:
        """Decode one LEB128 varint at pos and return (uval, next_pos)."""
        result = 0
        shift = 0
        end = len(buf)
        while pos < end:
            byte_val = buf[pos]
            pos += 1
            result |= (byte_val & 0x7F) << shift
            if not (byte_val & 0x80):
                return result, pos
            shift += 7
            if shift >= 70:
                raise ValueError("Malformed protobuf varint exceeds 10 bytes.")
        raise ValueError("Truncated protobuf varint.")

    @classmethod
    def skipField(cls, buf: bytes, pos: int, wire_type: int) -> int:
        """Advance pos past an unknown proto3 field by wire_type."""
        if wire_type == 0:
            _, next_pos = cls.decodeVarint(buf, pos)
            return next_pos
        if wire_type == 1:
            if pos + 8 > len(buf):
                raise ValueError("Truncated 64-bit protobuf field.")
            return pos + 8
        if wire_type == 2:
            length, body_pos = cls.decodeVarint(buf, pos)
            if body_pos + length > len(buf):
                raise ValueError("Truncated length-delimited protobuf field.")
            return body_pos + length
        if wire_type == 5:
            if pos + 4 > len(buf):
                raise ValueError("Truncated 32-bit protobuf field.")
            return pos + 4
        raise ValueError(f"Unsupported protobuf wire type: {wire_type}")

    @classmethod
    def _encodeLenField(cls, field_num: int, payload: bytes) -> bytes:
        """Encode one wire-type 2 length-delimited field."""
        tag = cls.encodeVarint((field_num << 3) | 2)
        return tag + cls.encodeVarint(len(payload)) + payload

    @classmethod
    def encodeDoubles(cls, field_num: int, values: Sequence[float]) -> bytes:
        """Encode repeated doubles as proto3 packed wire-type 2 bytes."""
        if not values:
            return b""
        packed = struct.pack(f"<{len(values)}d", *(float(v) for v in values))
        return cls._encodeLenField(field_num, packed)

    @staticmethod
    def decodeDoubles(payload: bytes) -> List[float]:
        """Decode packed IEEE-754 little-endian double payload into floats."""
        if len(payload) % 8 != 0:
            raise ValueError("Packed repeated double byte length not multiple of 8.")
        count = len(payload) // 8
        if count == 0:
            return []
        return list(struct.unpack(f"<{count}d", payload))

    @classmethod
    def _encodeMapEntry(
        cls, field_num: int, key: str, value: Any, is_double: bool
    ) -> bytes:
        """Encode one proto3 map entry submessage for metrics or attrs."""
        body = bytearray()
        if key:
            body.extend(cls._encodeLenField(1, key.encode("utf-8")))
        if is_double:
            fval = float(value)
            if fval != 0.0:
                body.extend(cls.encodeVarint((2 << 3) | 1))
                body.extend(struct.pack("<d", fval))
        else:
            sval = str(value)
            if sval:
                body.extend(cls._encodeLenField(2, sval.encode("utf-8")))
        return cls._encodeLenField(field_num, bytes(body))

    @classmethod
    def _decodeMapEntry(
        cls, sub_buf: bytes, is_double: bool
    ) -> Tuple[str, Any]:
        """Decode one proto3 map entry submessage into (key, value)."""
        key = ""
        val: Any = 0.0 if is_double else ""
        pos = 0
        end = len(sub_buf)
        while pos < end:
            tag, pos = cls.decodeVarint(sub_buf, pos)
            fnum, wtype = tag >> 3, tag & 0x07
            if fnum == 1 and wtype == 2:
                ln, pos = cls.decodeVarint(sub_buf, pos)
                if pos + ln > end:
                    raise ValueError("Truncated map key.")
                key = sub_buf[pos : pos + ln].decode("utf-8")
                pos += ln
            elif fnum == 2 and is_double and wtype == 1:
                if pos + 8 > end:
                    raise ValueError("Truncated double map value.")
                val = struct.unpack("<d", sub_buf[pos : pos + 8])[0]
                pos += 8
            elif fnum == 2 and not is_double and wtype == 2:
                ln, pos = cls.decodeVarint(sub_buf, pos)
                if pos + ln > end:
                    raise ValueError("Truncated string map value.")
                val = sub_buf[pos : pos + ln].decode("utf-8")
                pos += ln
            else:
                pos = cls.skipField(sub_buf, pos, wtype)
        return key, val

    @classmethod
    def encodeWire(
        cls,
        event: Mapping[str, Any],
        normalize_fn: Optional[Callable[[Mapping[str, Any]], Dict[str, Any]]] = None,
    ) -> bytes:
        """Serialize a QsEvent dict to deterministic proto3 wire bytes."""
        ev = normalize_fn(event) if normalize_fn else cls._defaultNormalize(event)
        parts: List[Tuple[int, bytes]] = []
        for num, fname in cls.STR_FIELDS:
            sval = ev[fname]
            if sval:
                parts.append((num, cls._encodeLenField(num, sval.encode("utf-8"))))
        for num, fname, _ in cls.INT_FIELDS:
            ival = ev[fname]
            if ival != 0:
                tag = cls.encodeVarint((num << 3) | 0)
                parts.append((num, tag + cls.encodeVarint(ival)))
        if ev["tags"]:
            t_bytes = b"".join(
                cls._encodeLenField(cls.TAGS_FIELD, t.encode("utf-8"))
                for t in ev["tags"]
            )
            parts.append((cls.TAGS_FIELD, t_bytes))
        if ev["metrics"]:
            m_bytes = b"".join(
                cls._encodeMapEntry(cls.METRICS_FIELD, k, v, True)
                for k, v in sorted(ev["metrics"].items())
            )
            parts.append((cls.METRICS_FIELD, m_bytes))
        if ev["attrs"]:
            a_bytes = b"".join(
                cls._encodeMapEntry(cls.ATTRS_FIELD, k, v, False)
                for k, v in sorted(ev["attrs"].items())
            )
            parts.append((cls.ATTRS_FIELD, a_bytes))
        if ev["values"]:
            parts.append(
                (cls.VALUES_FIELD, cls.encodeDoubles(cls.VALUES_FIELD, ev["values"]))
            )
        parts.sort(key=lambda item: item[0])
        return b"".join(chunk for _, chunk in parts)

    @classmethod
    def _emptyEvent(cls) -> Dict[str, Any]:
        """Initialize an empty 25-field QsEvent accumulator dictionary."""
        out: Dict[str, Any] = {fname: "" for _, fname in cls.STR_FIELDS}
        for _, fname, _ in cls.INT_FIELDS:
            out[fname] = 0
        out["tags"] = []
        out["metrics"] = {}
        out["attrs"] = {}
        out["values"] = []
        return out

    @classmethod
    def _decodeLenBlock(
        cls, fnum: int, sub: bytes, out: Dict[str, Any]
    ) -> None:
        """Apply one length-delimited field payload onto out."""
        if fnum in cls.STR_BY_NUM:
            out[cls.STR_BY_NUM[fnum]] = sub.decode("utf-8")
        elif fnum == cls.TAGS_FIELD:
            out["tags"].append(sub.decode("utf-8"))
        elif fnum == cls.METRICS_FIELD:
            mk, mv = cls._decodeMapEntry(sub, True)
            out["metrics"][mk] = mv
        elif fnum == cls.ATTRS_FIELD:
            ak, av = cls._decodeMapEntry(sub, False)
            out["attrs"][ak] = av
        elif fnum == cls.VALUES_FIELD:
            out["values"].extend(cls.decodeDoubles(sub))

    @classmethod
    def decodeWire(
        cls,
        data: bytes,
        normalize_fn: Optional[Callable[[Mapping[str, Any]], Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Decode proto3 wire bytes into a 25-field QsEvent dictionary."""
        out = cls._emptyEvent()
        pos = 0
        end = len(data)
        len_nums = (
            set(cls.STR_BY_NUM.keys())
            | {cls.TAGS_FIELD, cls.METRICS_FIELD, cls.ATTRS_FIELD, cls.VALUES_FIELD}
        )
        while pos < end:
            tag, pos = cls.decodeVarint(data, pos)
            fnum, wtype = tag >> 3, tag & 0x07
            if fnum == 0:
                raise ValueError("Invalid protobuf field number 0.")
            if fnum in len_nums and wtype == 2:
                ln, pos = cls.decodeVarint(data, pos)
                if pos + ln > end:
                    raise ValueError(f"Truncated length-delimited field {fnum}.")
                cls._decodeLenBlock(fnum, data[pos : pos + ln], out)
                pos += ln
            elif fnum in cls.INT_BY_NUM and wtype == 0:
                uval, pos = cls.decodeVarint(data, pos)
                fname, is64 = cls.INT_BY_NUM[fnum]
                if is64:
                    out[fname] = uval - (1 << 64) if uval >= (1 << 63) else uval
                else:
                    u32 = uval & 0xFFFFFFFF
                    out[fname] = u32 - (1 << 32) if u32 >= (1 << 31) else u32
            elif fnum == cls.VALUES_FIELD and wtype == 1:
                if pos + 8 > end:
                    raise ValueError("Truncated unpacked double field 20.")
                out["values"].append(struct.unpack("<d", data[pos : pos + 8])[0])
                pos += 8
            else:
                pos = cls.skipField(data, pos, wtype)
        return normalize_fn(out) if normalize_fn else cls._defaultNormalize(out)

    @classmethod
    def renderText(
        cls,
        event: Mapping[str, Any],
        normalize_fn: Optional[Callable[[Mapping[str, Any]], Dict[str, Any]]] = None,
    ) -> str:
        """Render QsEvent as human-readable textproto in pure Python."""
        ev = normalize_fn(event) if normalize_fn else cls._defaultNormalize(event)
        lines: List[str] = []
        ordered = sorted(
            [(n, k, "str") for n, k in cls.STR_FIELDS]
            + [(n, k, "int") for n, k, _ in cls.INT_FIELDS]
            + [
                (cls.TAGS_FIELD, "tags", "rep"),
                (cls.METRICS_FIELD, "metrics", "mdbl"),
                (cls.ATTRS_FIELD, "attrs", "mstr"),
                (cls.VALUES_FIELD, "values", "rdbl"),
            ],
            key=lambda x: x[0],
        )
        for _, fname, kind in ordered:
            val = ev[fname]
            if kind == "str" and val:
                lines.append(f"{fname}: {json.dumps(val, ensure_ascii=False)}")
            elif kind == "int" and val != 0:
                lines.append(f"{fname}: {val}")
            elif kind == "rep":
                for item in val:
                    lines.append(f"{fname}: {json.dumps(item, ensure_ascii=False)}")
            elif kind == "rdbl":
                for item in val:
                    lines.append(f"{fname}: {repr(float(item))}")
            elif kind in ("mdbl", "mstr"):
                for mk, mv in sorted(val.items()):
                    v_txt = (
                        repr(mv)
                        if kind == "mdbl"
                        else json.dumps(mv, ensure_ascii=False)
                    )
                    lines.append(f"{fname} {{")
                    lines.append(f"  key: {json.dumps(mk, ensure_ascii=False)}")
                    lines.append(f"  value: {v_txt}")
                    lines.append("}")
        return "\n".join(lines) + ("\n" if lines else "")

    @classmethod
    def _parseMapLines(
        cls, map_kind: str, body: str, raw: Dict[str, Any]
    ) -> None:
        """Parse key and value fields from a textproto map entry block."""
        k_match = re.search(r'\bkey\s*:\s*("(?:\\.|[^"\\])*")', body)
        if not k_match:
            return
        key = str(json.loads(k_match.group(1)))
        if map_kind == "metrics":
            v_match = re.search(r"\bvalue\s*:\s*([-+]?[0-9eE.+]+)", body)
            raw["metrics"][key] = float(v_match.group(1)) if v_match else 0.0
        else:
            v_match = re.search(r'\bvalue\s*:\s*("(?:\\.|[^"\\])*")', body)
            raw["attrs"][key] = (
                str(json.loads(v_match.group(1))) if v_match else ""
            )

    @classmethod
    def parseText(
        cls,
        text: str,
        normalize_fn: Optional[Callable[[Mapping[str, Any]], Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Parse textproto representation into a 25-field QsEvent dict."""
        raw: Dict[str, Any] = {
            "tags": [],
            "metrics": {},
            "attrs": {},
            "values": [],
        }
        str_names = {k for _, k in cls.STR_FIELDS}
        int_names = {k for _, k, _ in cls.INT_FIELDS}
        lines = text.splitlines()
        idx = 0
        while idx < len(lines):
            ln = lines[idx].strip()
            idx += 1
            if not ln or ln.startswith("#"):
                continue
            m_open = cls._MAP_OPEN_RE.match(ln)
            if m_open:
                map_kind, rest = m_open.group(1), m_open.group(2)
                buf = [rest]
                while "}" not in rest and idx < len(lines):
                    rest = lines[idx].strip()
                    idx += 1
                    buf.append(rest)
                cls._parseMapLines(map_kind, " ".join(buf), raw)
                continue
            m_kv = cls._LINE_KV_RE.match(ln)
            if not m_kv:
                raise ValueError(f"Unrecognized textproto line: {ln!r}")
            fname, val_tok = m_kv.group(1), m_kv.group(2).strip()
            if fname in str_names:
                raw[fname] = str(json.loads(val_tok))
            elif fname == "tags":
                raw["tags"].append(str(json.loads(val_tok)))
            elif fname == "values":
                if val_tok.startswith("[") and val_tok.endswith("]"):
                    inner = val_tok[1:-1].strip()
                    if inner:
                        raw["values"].extend(
                            float(tok.strip()) for tok in inner.split(",")
                        )
                else:
                    raw["values"].append(float(val_tok))
            elif fname in int_names:
                raw[fname] = int(val_tok)
            else:
                raise ValueError(f"Unknown QsEvent textproto field: {fname!r}")
        return normalize_fn(raw) if normalize_fn else cls._defaultNormalize(raw)
