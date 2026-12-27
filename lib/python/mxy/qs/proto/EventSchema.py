"""Canonical Tier-2 QsEvent proto3 schema, wire codec, and textproto bridge."""

import json
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .EventWireCodec import EventWireCodec
from mxy import qs  # Paths

try:
    from google.protobuf import (
        descriptor_pb2 as _dpb,
        descriptor_pool as _dpool,
        message_factory as _mfac,
        text_format as _tformat,
    )
    _HAS_PROTOBUF_PKG = True
except Exception:
    _dpb = None
    _dpool = None
    _mfac = None
    _tformat = None
    _HAS_PROTOBUF_PKG = False

try:
    from google.protobuf import (
        descriptor_pb2 as _dpb,
        descriptor_pool as _dpool,
        message_factory as _mfac,
        text_format as _tformat,
    )
    _HAS_PROTOBUF_PKG = True
except Exception:
    _dpb = None
    _dpool = None
    _mfac = None
    _tformat = None
    _HAS_PROTOBUF_PKG = False


class EventSchema:
    """Defines Tier-2 QsEvent proto3 schema with pure-Python wire parity."""

    PROTO_FILE = "mxy/qs/proto/qs_event.proto"
    PROTO_PKG = "mxy.qs.proto"
    MESSAGE_NAME = "QsEvent"
    FULL_NAME = "mxy.qs.proto.QsEvent"
    DEFAULT_PRIVACY = "private"

    STR_FIELDS: Tuple[Tuple[int, str], ...] = EventWireCodec.STR_FIELDS
    INT_FIELDS: Tuple[Tuple[int, str, bool], ...] = EventWireCodec.INT_FIELDS
    STR_BY_NUM: Dict[int, str] = EventWireCodec.STR_BY_NUM
    INT_BY_NUM: Dict[int, Tuple[str, bool]] = EventWireCodec.INT_BY_NUM
    CANONICAL_KEYS = frozenset(
        [k for _, k in STR_FIELDS]
        + [k for _, k, _ in INT_FIELDS]
        + ["tags", "metrics", "attrs", "values"]
    )

    _MSG_CLS_CACHE: Optional[Any] = None
    _MSG_CLS_LOADED: bool = False

    @classmethod
    def _addField(
        cls,
        msg_pb: Any,
        name: str,
        number: int,
        field_type: int,
        label: int,
        type_name: str = "",
    ) -> None:
        """Append one FieldDescriptorProto onto a DescriptorProto message."""
        fld = msg_pb.field.add()
        fld.name = name
        fld.number = number
        fld.type = field_type
        fld.label = label
        if type_name:
            fld.type_name = type_name

    @classmethod
    def _addMapEntry(
        cls, msg_pb: Any, entry_name: str, val_type: int
    ) -> None:
        """Append a proto3 map_entry nested DescriptorProto onto msg_pb."""
        fdp = _dpb.FieldDescriptorProto
        entry = msg_pb.nested_type.add()
        entry.name = entry_name
        entry.options.map_entry = True
        cls._addField(entry, "key", 1, fdp.TYPE_STRING, fdp.LABEL_OPTIONAL)
        cls._addField(entry, "value", 2, val_type, fdp.LABEL_OPTIONAL)

    @classmethod
    def _buildMessageClass(cls) -> Optional[Any]:
        """Compile dynamic proto3 QsEvent message class via DescriptorPool."""
        if not _HAS_PROTOBUF_PKG:
            return None
        fdp = _dpb.FieldDescriptorProto
        file_pb = _dpb.FileDescriptorProto()
        file_pb.name = cls.PROTO_FILE
        file_pb.package = cls.PROTO_PKG
        file_pb.syntax = "proto3"
        msg_pb = file_pb.message_type.add()
        msg_pb.name = cls.MESSAGE_NAME
        for num, fname in cls.STR_FIELDS:
            cls._addField(msg_pb, fname, num, fdp.TYPE_STRING, fdp.LABEL_OPTIONAL)
        for num, fname, is64 in cls.INT_FIELDS:
            ftype = fdp.TYPE_INT64 if is64 else fdp.TYPE_INT32
            cls._addField(msg_pb, fname, num, ftype, fdp.LABEL_OPTIONAL)
        cls._addField(msg_pb, "tags", 14, fdp.TYPE_STRING, fdp.LABEL_REPEATED)
        cls._addMapEntry(msg_pb, "MetricsEntry", fdp.TYPE_DOUBLE)
        cls._addMapEntry(msg_pb, "AttrsEntry", fdp.TYPE_STRING)
        cls._addField(
            msg_pb, "metrics", 15, fdp.TYPE_MESSAGE, fdp.LABEL_REPEATED,
            f".{cls.FULL_NAME}.MetricsEntry",
        )
        cls._addField(
            msg_pb, "attrs", 16, fdp.TYPE_MESSAGE, fdp.LABEL_REPEATED,
            f".{cls.FULL_NAME}.AttrsEntry",
        )
        cls._addField(
            msg_pb, "values", EventWireCodec.VALUES_FIELD,
            fdp.TYPE_DOUBLE, fdp.LABEL_REPEATED,
        )
        pool = _dpool.DescriptorPool()
        pool.Add(file_pb)
        desc = pool.FindMessageTypeByName(cls.FULL_NAME)
        get_cls = getattr(_mfac, "GetMessageClass", None)
        if callable(get_cls):
            return get_cls(desc)
        return _mfac.MessageFactory(pool).GetPrototype(desc)

    @classmethod
    def messageClass(cls) -> Optional[Any]:
        """Return compiled dynamic QsEvent protobuf class or None."""
        if not cls._MSG_CLS_LOADED:
            cls._MSG_CLS_LOADED = True
            try:
                cls._MSG_CLS_CACHE = cls._buildMessageClass()
            except Exception:
                cls._MSG_CLS_CACHE = None
        return cls._MSG_CLS_CACHE

    @classmethod
    def hasProtobuf(cls) -> bool:
        """Return True when dynamic google.protobuf message class is active."""
        return cls.messageClass() is not None

    @staticmethod
    def _coerceInt(val: Any, min_val: int, max_val: int) -> int:
        """Convert val to an integer clamped within signed protobuf bounds."""
        if val is None or val == "":
            return 0
        iv = int(round(float(val))) if isinstance(val, float) else int(val)
        return max(min_val, min(max_val, iv))

    @classmethod
    def normalizeEvent(
        cls,
        raw: Mapping[str, Any],
        default_stream: str = "",
        default_account: str = "",
    ) -> Dict[str, Any]:
        """Normalize a mapping into a canonical 25-field QsEvent dictionary."""
        if not isinstance(raw, Mapping):
            raise TypeError("QsEvent input must be a mapping.")
        ev: Dict[str, Any] = {
            fname: str(raw.get(fname) or "") for _, fname in cls.STR_FIELDS
        }
        if not ev["stream"] and default_stream:
            ev["stream"] = str(default_stream)
        if not ev["account"] and default_account:
            ev["account"] = str(default_account)
        if not ev["privacy_tier"]:
            ev["privacy_tier"] = cls.DEFAULT_PRIVACY
        for _, fname, is64 in cls.INT_FIELDS:
            lo = -(1 << 63) if is64 else -(1 << 31)
            hi = (1 << 63) - 1 if is64 else (1 << 31) - 1
            ev[fname] = cls._coerceInt(raw.get(fname), lo, hi)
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
        raw_vals = raw.get("values")
        if isinstance(raw_vals, (int, float)) and not isinstance(raw_vals, bool):
            ev["values"] = [float(raw_vals)]
        else:
            ev["values"] = [float(v) for v in (raw_vals or ())]
        return ev

    @classmethod
    def _extractBody(cls, record: Mapping[str, Any]) -> Tuple[str, str]:
        """Extract canonical text_body and its source field marker from record."""
        if "text_body" in record and record.get("text_body") is not None:
            return str(record["text_body"]), "text_body"
        if (
            "content_markdown" in record
            and record.get("content_markdown") is not None
        ):
            return str(record["content_markdown"]), "content_markdown"
        prompt_obj = record.get("prompt")
        if isinstance(prompt_obj, Mapping) and "markdown" in prompt_obj:
            return str(prompt_obj.get("markdown") or ""), "prompt.markdown"
        return "", ""

    @classmethod
    def _buildResidualJson(
        cls, record: Mapping[str, Any], body_src: str
    ) -> str:
        """Serialize residual non-canonical fields without duplicating text_body."""
        extra_keys = set(record.keys()) - cls.CANONICAL_KEYS
        if not extra_keys:
            return str(record.get("payload_json") or "")
        residual: Dict[str, Any] = dict(record)
        if body_src == "prompt.markdown" and isinstance(
            residual.get("prompt"), Mapping
        ):
            p_copy = dict(residual["prompt"])
            p_copy.pop("markdown", None)
            residual["prompt"] = p_copy
            residual["__qs_body"] = "prompt.markdown"
        elif body_src == "content_markdown" and "content_markdown" in residual:
            residual.pop("content_markdown", None)
            residual["__qs_body"] = "content_markdown"
        elif body_src == "text_body" and "text_body" in residual:
            residual.pop("text_body", None)
            residual["__qs_body"] = "text_body"
        return json.dumps(
            residual, ensure_ascii=False, separators=(",", ":"), sort_keys=True
        )

    @staticmethod
    def _dayMetrics(record: Mapping[str, Any]) -> Dict[str, float]:
        """Extract standard token metrics from a Tier-2 daily ledger row."""
        metrics: Dict[str, float] = {}
        for mkey in (
            "prompt_tokens",
            "thinking_tokens",
            "response_tokens",
            "total_tokens",
        ):
            if record.get(mkey) is not None:
                metrics[mkey] = float(record[mkey])
        return metrics

    @classmethod
    def fromDayRecord(
        cls,
        record: Mapping[str, Any],
        stream: str = "",
        account: str = "",
    ) -> Dict[str, Any]:
        """Convert a Tier-2 daily JSONL ledger row into canonical QsEvent."""
        if not isinstance(record, Mapping):
            raise TypeError("Day record must be a mapping.")
        is_canon = "event_kind" in record and "record_kind" not in record
        if is_canon and "start_epoch_ms" in record:
            return cls.normalizeEvent(record, stream, account)
        rec_kind = str(
            record.get("event_kind")
            or record.get("record_kind")
            or record.get("event_type")
            or ""
        )
        rec_id = str(
            record.get("event_id")
            or record.get("record_id")
            or record.get("turn_id")
            or ""
        )
        ts_sec = float(record.get("timestamp_epoch") or 0.0)
        start_ms = (
            int(record["start_epoch_ms"])
            if record.get("start_epoch_ms") is not None
            else int(round(ts_sec * 1000.0))
        )
        end_ms = (
            int(record["end_epoch_ms"])
            if record.get("end_epoch_ms") is not None
            else start_ms
        )
        text_body, body_src = cls._extractBody(record)
        eff_stream = str(record.get("stream") or stream or "")
        if not eff_stream and rec_kind.startswith("gemini_"):
            eff_stream = qs.Paths.STREAM_GEMINI
        eff_acct = str(
            record.get("account") or record.get("account_email") or account or ""
        )
        return cls.normalizeEvent(
            {
                "event_id": rec_id,
                "stream": eff_stream,
                "event_kind": rec_kind,
                "account": eff_acct,
                "actor": str(record.get("actor") or record.get("capture_source") or ""),
                "start_epoch_ms": start_ms,
                "end_epoch_ms": end_ms,
                "entity_ref": str(record.get("entity_ref") or record.get("chat_id") or ""),
                "significance": int(record.get("significance") or 0),
                "privacy_tier": str(record.get("privacy_tier") or cls.DEFAULT_PRIVACY),
                "date_ymd": str(record.get("date_ymd") or ""),
                "title": str(record.get("title") or record.get("chat_title") or ""),
                "text_body": text_body,
                "tags": list(record.get("tags") or ()),
                "metrics": cls._dayMetrics(record),
                "attrs": dict(record.get("attrs") or {}),
                "payload_json": cls._buildResidualJson(record, body_src),
                "duration_sec": record.get("duration_sec") or 0,
                "subaccount": str(record.get("subaccount") or ""),
                "values": record.get("values") or (),
                "src": str(record.get("src") or ""),
                "src2": str(record.get("src2") or ""),
                "dest": str(record.get("dest") or ""),
                "dest2": str(record.get("dest2") or ""),
                "url": str(record.get("url") or ""),
            }
        )

    @classmethod
    def toDayRecord(cls, event: Mapping[str, Any]) -> Dict[str, Any]:
        """Convert a canonical QsEvent dict back into a Tier-2 day record."""
        ev = cls.normalizeEvent(event)
        raw_payload = ev.get("payload_json") or ""
        if raw_payload:
            try:
                parsed = json.loads(raw_payload)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict) and (
                "record_kind" in parsed or "timestamp_epoch" in parsed
            ):
                body_src = parsed.pop("__qs_body", None)
                if body_src == "prompt.markdown" and isinstance(
                    parsed.get("prompt"), dict
                ):
                    parsed["prompt"]["markdown"] = ev["text_body"]
                elif body_src == "content_markdown":
                    parsed["content_markdown"] = ev["text_body"]
                elif body_src == "text_body":
                    parsed["text_body"] = ev["text_body"]
                if not parsed.get("record_id") and ev["event_id"]:
                    parsed["record_id"] = ev["event_id"]
                if not parsed.get("date_ymd") and ev["date_ymd"]:
                    parsed["date_ymd"] = ev["date_ymd"]
                return parsed
        return ev

    @classmethod
    def residualKeys(cls, event: Mapping[str, Any]) -> Dict[str, int]:
        """Return unmodeled payload_json keys mapped to UTF-8 byte sizes."""
        raw_payload = str(event.get("payload_json") or "").strip()
        if not raw_payload:
            return {}
        try:
            parsed = json.loads(raw_payload)
        except ValueError:
            return {}
        if not isinstance(parsed, Mapping):
            return {}
        sizes: Dict[str, int] = {}
        for key, val in parsed.items():
            s_key = str(key)
            if s_key.startswith("__qs_"):
                continue
            enc = json.dumps(val, ensure_ascii=False, separators=(",", ":")).encode(
                "utf-8"
            )
            sizes[s_key] = len(enc)
        return sizes

    @classmethod
    def encodePure(cls, event: Mapping[str, Any]) -> bytes:
        """Serialize a QsEvent dict using the pure-Python proto3 wire codec."""
        return EventWireCodec.encodeWire(event, normalize_fn=cls.normalizeEvent)

    @classmethod
    def decodePure(cls, data: bytes) -> Dict[str, Any]:
        """Decode proto3 wire bytes using the pure-Python wire codec."""
        return EventWireCodec.decodeWire(data, normalize_fn=cls.normalizeEvent)

    @classmethod
    def _dictToProto(cls, event: Mapping[str, Any]) -> Any:
        """Populate a compiled google.protobuf QsEvent message from event."""
        msg_cls = cls.messageClass()
        if msg_cls is None:
            raise RuntimeError("google.protobuf runtime is unavailable.")
        ev = cls.normalizeEvent(event)
        msg = msg_cls()
        for _, fname in cls.STR_FIELDS:
            if ev[fname]:
                setattr(msg, fname, ev[fname])
        for _, fname, _ in cls.INT_FIELDS:
            if ev[fname]:
                setattr(msg, fname, ev[fname])
        if ev["tags"]:
            msg.tags.extend(ev["tags"])
        for mk, mv in sorted(ev["metrics"].items()):
            msg.metrics[mk] = mv
        for ak, av in sorted(ev["attrs"].items()):
            msg.attrs[ak] = av
        if ev["values"]:
            msg.values.extend(ev["values"])
        return msg

    @classmethod
    def _protoToDict(cls, msg: Any) -> Dict[str, Any]:
        """Extract a canonical QsEvent dictionary from a protobuf message."""
        raw: Dict[str, Any] = {
            fname: getattr(msg, fname) for _, fname in cls.STR_FIELDS
        }
        for _, fname, _ in cls.INT_FIELDS:
            raw[fname] = int(getattr(msg, fname))
        raw["tags"] = list(msg.tags)
        raw["metrics"] = dict(msg.metrics)
        raw["attrs"] = dict(msg.attrs)
        raw["values"] = [float(v) for v in msg.values]
        return cls.normalizeEvent(raw)

    @classmethod
    def encodeEvent(cls, event: Mapping[str, Any], use_pure: bool = False) -> bytes:
        """Serialize a QsEvent dict to deterministic proto3 wire bytes."""
        if use_pure or not cls.hasProtobuf():
            return cls.encodePure(event)
        msg = cls._dictToProto(event)
        return bytes(msg.SerializeToString(deterministic=True))

    @classmethod
    def decodeEvent(cls, data: bytes, use_pure: bool = False) -> Dict[str, Any]:
        """Parse proto3 wire bytes into a canonical QsEvent dict."""
        if use_pure or not cls.hasProtobuf():
            return cls.decodePure(data)
        msg_cls = cls.messageClass()
        msg = msg_cls()
        try:
            msg.ParseFromString(data)
        except Exception as exc:
            raise ValueError(f"Failed to parse QsEvent protobuf bytes: {exc}") from exc
        return cls._protoToDict(msg)

    @classmethod
    def _renderTextPure(cls, event: Mapping[str, Any]) -> str:
        """Render QsEvent as textproto without requiring google.protobuf."""
        return EventWireCodec.renderText(event, normalize_fn=cls.normalizeEvent)

    @classmethod
    def _parseTextPure(cls, text: str) -> Dict[str, Any]:
        """Parse textproto representation using pure Python."""
        return EventWireCodec.parseText(text, normalize_fn=cls.normalizeEvent)

    @classmethod
    def toTextproto(cls, event: Mapping[str, Any], use_pure: bool = False) -> str:
        """Render a QsEvent dict as human-readable textproto."""
        if use_pure or not cls.hasProtobuf() or _tformat is None:
            return cls._renderTextPure(event)
        msg = cls._dictToProto(event)
        return str(_tformat.MessageToString(msg, as_utf8=True))

    @classmethod
    def fromTextproto(cls, text: str, use_pure: bool = False) -> Dict[str, Any]:
        """Parse textproto representation into a canonical QsEvent dict."""
        if use_pure or not cls.hasProtobuf() or _tformat is None:
            return cls._parseTextPure(text)
        msg_cls = cls.messageClass()
        msg = msg_cls()
        try:
            _tformat.Parse(text, msg)
        except Exception as exc:
            raise ValueError(f"Failed to parse QsEvent textproto: {exc}") from exc
        return cls._protoToDict(msg)
