"""Direct SENSITIVE local-overlay and Tier-2 persistence for private diary."""

import datetime
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from mxy import qs  # Paths
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import privacy, proto  # SensitivityClassifier, DayLedgerAdapter

_AtomicWriter = getattr(
    workspace.AtomicFileWriter,
    "AtomicFileWriter",
    workspace.AtomicFileWriter,
)


class DiaryStore:
    """Persists local diary sessions and SENSITIVE Tier-2 daily ledger events."""

    STREAM_NAME = "diary"
    SCOPE_NAME = "local"
    DEFAULT_FACETS = (privacy.SensitivityClassifier.FACET_HEDONIA_REFLECTIVE,)

    def __init__(
        self,
        paths: Optional[Any] = None,
        *,
        local_qs_dir: Optional[str | Path] = None,
        environ: Optional[Mapping[str, str]] = None,
        clock_fn: Optional[Callable[[], datetime.datetime]] = None,
    ) -> None:
        """Bind qs.Paths, local overlay root, and optional deterministic clock."""
        self.paths = paths if paths is not None else qs.Paths()
        self._environ: Mapping[str, str] = (
            environ if environ is not None else os.environ
        )
        self._explicit_local: Optional[Path] = (
            Path(local_qs_dir).expanduser().resolve()
            if local_qs_dir is not None
            else None
        )
        self._clock_fn = clock_fn or (
            lambda: datetime.datetime.now(tz=datetime.timezone.utc)
        )

    def diaryDir(self) -> Path:
        """Resolve private local diary root under METAXY_ROOT/local/qs/diary."""
        if self._explicit_local is not None:
            return self._explicit_local / "diary"
        mxy_root = str(self._environ.get("METAXY_ROOT") or "").strip()
        if mxy_root:
            return (Path(mxy_root).expanduser() / "local" / "qs" / "diary").resolve()
        return (self.paths.dataDir() / "local" / "diary").resolve()

    def sessionsDir(self) -> Path:
        """Return directory storing per-session JSON transcripts."""
        return self.diaryDir() / "sessions"

    def mintSessionId(
        self, seed: str = "", *, date_ymd: Optional[str] = None
    ) -> str:
        """Mint deterministic local session ID diary-YYYYMMDD-<hex8>."""
        now_dt = self._clock_fn()
        ymd = (date_ymd or now_dt.strftime("%Y-%m-%d")).replace("-", "")[:8]
        material = f"{ymd}|{seed or now_dt.isoformat()}"
        digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:8]
        return f"diary-{ymd}-{digest}"

    def sessionPath(self, session_id: str) -> Path:
        """Return validated JSON path for one local diary session."""
        clean = str(session_id or "").strip()
        if not clean or "/" in clean or "\\" in clean or ".." in clean:
            raise ValueError(f"Invalid diary session_id: {session_id!r}")
        return self.sessionsDir() / f"{clean}.json"

    def loadSession(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Load one persisted diary session JSON or return None if absent."""
        path = self.sessionPath(session_id)
        if not path.is_file():
            return None
        return dict(json.loads(path.read_text(encoding="utf-8")))

    def listSessions(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Return newest-first summary dicts for local diary sessions."""
        root = self.sessionsDir()
        if not root.is_dir():
            return []
        files = sorted(
            (p for p in root.iterdir() if p.is_file() and p.suffix == ".json"),
            key=lambda p: p.name,
            reverse=True,
        )[: max(1, int(limit))]
        out: List[Dict[str, Any]] = []
        for path in files:
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            out.append(
                {
                    "session_id": str(doc.get("session_id") or path.stem),
                    "title": str(doc.get("title") or path.stem),
                    "persona": str(doc.get("persona") or ""),
                    "privacy_tier": str(doc.get("privacy_tier") or "sensitive"),
                    "facets": list(doc.get("facets") or ()),
                    "turn_count": len(doc.get("turns") or ()),
                    "updated_at": str(doc.get("updated_at") or ""),
                }
            )
        return out

    @classmethod
    def _normFacets(
        cls, facets: Optional[Iterable[str]], prompt: str
    ) -> List[str]:
        """Validate orthogonal facets and add hedonia_explicit on [X]/'/x'."""
        clf = privacy.SensitivityClassifier
        raw = list(facets) if facets is not None else list(cls.DEFAULT_FACETS)
        valid = set(clf._normalizeFacets(raw, strict=True))
        verdict = clf().classify({"prompt_markdown": prompt}, stream="diary")
        valid.update(verdict.get("facets") or ())
        if not valid:
            valid.add(clf.FACET_HEDONIA_REFLECTIVE)
        return sorted(valid)

    def _writeTier2Event(
        self,
        session_id: str,
        turn_doc: Mapping[str, Any],
        *,
        persona: str,
        model: str,
        title: str,
    ) -> Path:
        """Append one SENSITIVE QsEvent into Tier-2 qs/data/stream/diary/local."""
        days_dir = self.paths.streamDir(self.STREAM_NAME, self.SCOPE_NAME) / "days"
        adapter = proto.DayLedgerAdapter(
            days_dir, stream=self.STREAM_NAME, account=self.SCOPE_NAME
        )
        ymd = str(turn_doc["date_ymd"])
        existing: List[Dict[str, Any]] = (
            list(adapter.loadDay(ymd, as_day_record=False))
            if adapter.existingPaths(ymd)
            else []
        )
        epoch_ms = int(turn_doc["epoch_ms"])
        turn_idx = int(turn_doc["turn_index"])
        facets = list(turn_doc["facets"])
        body_parts = [f"Prompt: {turn_doc['prompt']}"]
        if turn_doc.get("reasoning"):
            body_parts.append(f"Reasoning: {turn_doc['reasoning']}")
        body_parts.append(f"Response: {turn_doc['response']}")
        ev = {
            "event_id": f"{session_id}:t{turn_idx:03d}",
            "stream": self.STREAM_NAME,
            "event_kind": "diary_turn",
            "account": self.SCOPE_NAME,
            "actor": "user",
            "start_epoch_ms": epoch_ms,
            "end_epoch_ms": epoch_ms,
            "date_ymd": ymd,
            "title": title,
            "text_body": "\n\n".join(body_parts),
            "entity_ref": session_id,
            "tags": ["diary", *facets],
            "privacy_tier": privacy.SensitivityClassifier.TIER_SENSITIVE,
            "attrs": {
                "session_id": session_id,
                "turn_index": str(turn_idx),
                "persona": persona,
                "model": model,
                "facets": ",".join(facets),
            },
        }
        existing.append(ev)
        adapter.writeDay(ymd, existing, fmt=proto.DayLedgerAdapter.FMT_PBL_GZ)
        return days_dir

    def appendTurn(
        self,
        session_id: str,
        prompt: str,
        response: str,
        *,
        reasoning: str = "",
        persona: str = "supportive",
        model: str = "complex-model",
        facets: Optional[Sequence[str]] = None,
        title: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Persist one diary turn atomically as privacy_tier=sensitive."""
        now_dt = self._clock_fn().astimezone(datetime.timezone.utc)
        ymd = now_dt.strftime("%Y-%m-%d")
        iso_ts = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        epoch_ms = int(now_dt.timestamp() * 1000)
        eff_facets = self._normFacets(facets, prompt)
        sess_path = self.sessionPath(session_id)
        doc = self.loadSession(session_id) or {
            "session_id": session_id,
            "title": title or f"Local Diary {ymd}",
            "persona": persona,
            "model": model,
            "privacy_tier": privacy.SensitivityClassifier.TIER_SENSITIVE,
            "facets": list(eff_facets),
            "created_at": iso_ts,
            "updated_at": iso_ts,
            "turns": [],
        }
        if title:
            doc["title"] = title
        turns = list(doc.get("turns") or ())
        turn_doc = {
            "turn_index": len(turns) + 1,
            "timestamp_iso": iso_ts,
            "date_ymd": ymd,
            "epoch_ms": epoch_ms,
            "prompt": str(prompt),
            "reasoning": str(reasoning or ""),
            "response": str(response),
            "privacy_tier": privacy.SensitivityClassifier.TIER_SENSITIVE,
            "facets": eff_facets,
        }
        turns.append(turn_doc)
        doc["turns"] = turns
        doc["updated_at"] = iso_ts
        doc["privacy_tier"] = privacy.SensitivityClassifier.TIER_SENSITIVE
        doc["facets"] = sorted(set(doc.get("facets") or ()) | set(eff_facets))
        sess_path.parent.mkdir(parents=True, exist_ok=True)
        _AtomicWriter.write_json_atomic(sess_path, doc)
        tier2_dir = self._writeTier2Event(
            session_id,
            turn_doc,
            persona=persona,
            model=model,
            title=str(doc["title"]),
        )
        return {
            "session_id": session_id,
            "turn_index": turn_doc["turn_index"],
            "privacy_tier": privacy.SensitivityClassifier.TIER_SENSITIVE,
            "facets": eff_facets,
            "session_path": str(sess_path),
            "tier2_days_dir": str(tier2_dir),
            "turn": turn_doc,
        }
