"""Cross-stream privacy auditor reporting unclassified scopes, dirs, and domains."""

import argparse
from collections import Counter
import json
from pathlib import Path, PurePosixPath
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import urlparse

from .SensitivityClassifier import SensitivityClassifier
from mxy import qs  # Paths
from mxy.core import log  # TextTable
from mxy.qs import proto  # DayLedgerAdapter, EventFrameStore


class PrivacyAuditor:
    """Scans Tier-2 daily ledgers to surface unclassified scopes, dirs, domains."""

    _URL_RE = re.compile(r"https?://[^\s<>\"')]+", re.IGNORECASE)
    _PATH_KEYS = ("path", "file_path", "filepath", "cwd", "dir", "media_path")
    _URL_KEYS = ("url", "href", "domain", "host_domain", "site")
    _DAY_FMTS = (
        proto.DayLedgerAdapter.FMT_PBL_GZ,
        proto.DayLedgerAdapter.FMT_PBL,
        proto.DayLedgerAdapter.FMT_JSONL,
    )

    def __init__(
        self,
        paths: Optional[Any] = None,
        classifier: Optional[SensitivityClassifier] = None,
        config_path: Optional[str | Path] = None,
    ) -> None:
        """Bind qs.Paths and a read-only SensitivityClassifier."""
        self.paths = paths if paths is not None else qs.Paths()
        self.classifier = (
            classifier
            if classifier is not None
            else SensitivityClassifier.fromPaths(
                self.paths, config_path=config_path
            )
        )

    @classmethod
    def fromPaths(
        cls,
        paths: Optional[Any] = None,
        config_path: Optional[str | Path] = None,
    ) -> "PrivacyAuditor":
        """Construct a PrivacyAuditor anchored to Paths.privacyConfigPath()."""
        return cls(paths=paths, config_path=config_path)

    @staticmethod
    def _normDomain(raw: str) -> str:
        """Extract lowercase hostname from a URL or domain token."""
        txt = str(raw or "").strip().lower()
        if not txt:
            return ""
        if "://" in txt:
            host = (urlparse(txt).hostname or "").strip().lower()
        else:
            host = txt.split("/", 1)[0].split(":", 1)[0].strip().lower()
        return host[4:] if host.startswith("www.") else host

    @staticmethod
    def _parentDir(raw_path: str) -> str:
        """Normalize a filesystem path to its parent directory string."""
        cleaned = str(raw_path or "").strip().replace("\\", "/")
        if not cleaned or cleaned in (".", "/"):
            return ""
        posix = PurePosixPath(cleaned)
        if posix.suffix:
            parent = str(posix.parent)
            return "" if parent in (".", "") else parent
        return cleaned.rstrip("/")

    @classmethod
    def _readLedgerDay(
        cls, adapter: Any, days_dir: Path, date_ymd: str
    ) -> List[Dict[str, Any]]:
        """Read one day from nested days/YYYY/ or flat days/ fallback."""
        if adapter.existingPaths(date_ymd):
            return list(adapter.loadDay(date_ymd, as_day_record=False))
        for fmt in cls._DAY_FMTS:
            flat_p = days_dir / f"{date_ymd}.{fmt}"
            if not flat_p.is_file():
                continue
            if fmt == proto.DayLedgerAdapter.FMT_JSONL:
                rows: List[Dict[str, Any]] = []
                for line in flat_p.read_text(encoding="utf-8").splitlines():
                    stripped = line.strip()
                    if stripped:
                        rows.append(json.loads(stripped))
                return rows
            return list(
                proto.EventFrameStore.readEvents(
                    flat_p, recover_tail=True, as_day_record=False
                )
            )
        return []

    def _discoverTargets(
        self,
        streams: Optional[Sequence[str]] = None,
        scopes: Optional[Sequence[str]] = None,
    ) -> List[Tuple[str, str, Path]]:
        """Discover (stream, scope, days_dir) tuples dynamically on disk."""
        root = self.paths.streamRootDir()
        if not root.is_dir():
            return []
        s_filt = {str(s).strip().lower() for s in (streams or ()) if str(s).strip()}
        sc_filt = {str(s).strip().lower() for s in (scopes or ()) if str(s).strip()}
        found: List[Tuple[str, str, Path]] = []
        for s_dir in sorted(root.iterdir(), key=lambda p: p.name):
            if not s_dir.is_dir() or s_dir.name.startswith((".", "_")):
                continue
            s_name = s_dir.name
            if s_filt and s_name.lower() not in s_filt:
                continue
            for sc_dir in sorted(s_dir.iterdir(), key=lambda p: p.name):
                if not sc_dir.is_dir() or sc_dir.name.startswith((".", "_")):
                    continue
                if sc_filt and sc_dir.name.lower() not in sc_filt:
                    continue
                days_dir = sc_dir / "days"
                if days_dir.is_dir():
                    found.append((s_name, sc_dir.name, days_dir))
        return found

    def _collectEventSignals(
        self,
        ev: Mapping[str, Any],
        dir_counts: Counter[str],
        dom_counts: Counter[str],
    ) -> None:
        """Tally unclassified media directories and URL domains for one event."""
        attrs = ev.get("attrs") if isinstance(ev.get("attrs"), Mapping) else {}
        for src in (ev, attrs):
            for k in self._PATH_KEYS:
                val = src.get(k)
                if isinstance(val, str) and val.strip():
                    p_dir = self._parentDir(val)
                    if p_dir and not self.classifier.isPathKnown(p_dir):
                        dir_counts[p_dir] += 1
            for k in self._URL_KEYS:
                val = src.get(k)
                if isinstance(val, str) and val.strip():
                    dom = self._normDomain(val)
                    if dom and not self.classifier.isDomainKnown(dom):
                        dom_counts[dom] += 1
        for key in ("title", "text_body"):
            val = ev.get(key)
            if isinstance(val, str) and "http" in val.lower():
                for match in self._URL_RE.findall(val):
                    dom = self._normDomain(match)
                    if dom and not self.classifier.isDomainKnown(dom):
                        dom_counts[dom] += 1

    def audit(
        self,
        streams: Optional[Sequence[str]] = None,
        scopes: Optional[Sequence[str]] = None,
        max_days: Optional[int] = None,
        top_n: int = 20,
    ) -> Dict[str, Any]:
        """Scan Tier-2 streams and return unclassified scopes, dirs, domains."""
        targets = self._discoverTargets(streams=streams, scopes=scopes)
        scope_counts: Counter[Tuple[str, str]] = Counter()
        dir_counts: Counter[str] = Counter()
        dom_counts: Counter[str] = Counter()
        streams_seen: List[str] = []
        events_scanned = 0
        days_scanned = 0

        for s_name, sc_name, days_dir in targets:
            if s_name not in streams_seen:
                streams_seen.append(s_name)
            adapter = proto.DayLedgerAdapter(days_dir, stream=s_name, account=sc_name)
            dates = adapter.listDates()
            if max_days is not None and max_days > 0:
                dates = dates[-int(max_days):]
            scope_known = self.classifier.isScopeKnown(sc_name)
            for ymd in dates:
                days_scanned += 1
                for ev in self._readLedgerDay(adapter, days_dir, ymd):
                    events_scanned += 1
                    if not scope_known:
                        scope_counts[(s_name, sc_name)] += 1
                    verdict = self.classifier.classify(
                        ev, stream=s_name, scope=sc_name
                    )
                    if verdict["tier"] == SensitivityClassifier.TIER_SENSITIVE:
                        continue
                    self._collectEventSignals(ev, dir_counts, dom_counts)

        limit = max(1, int(top_n))
        return {
            "config_path": str(self.classifier.config_path or ""),
            "config_loaded": bool(self.classifier.config_loaded),
            "streams_scanned": sorted(streams_seen),
            "days_scanned": days_scanned,
            "events_scanned": events_scanned,
            "unclassified_scopes": [
                {"stream": s, "scope": sc, "events": n}
                for (s, sc), n in scope_counts.most_common(limit)
            ],
            "unclassified_dirs": [
                {"dir": d, "events": n} for d, n in dir_counts.most_common(limit)
            ],
            "unclassified_domains": [
                {"domain": d, "events": n} for d, n in dom_counts.most_common(limit)
            ],
            "template_snippet": SensitivityClassifier.templateConfig(),
        }

    @classmethod
    def formatReport(cls, result: Mapping[str, Any], max_width: int = 80) -> str:
        """Render <=80-col TextTable privacy audit summary and config hint."""
        cfg_state = "loaded" if result.get("config_loaded") else "defaults-only"
        streams_s = ",".join(result.get("streams_scanned") or ()) or "none"
        summary = log.TextTable(
            [
                {"key": "metric", "label": "METRIC", "width": 16, "align": "left"},
                {"key": "value", "label": "VALUE", "width": max_width - 20, "align": "left"},
            ],
            title="[PRIVACY AUDIT]",
            max_width=max_width,
        )
        blocks: List[str] = [
            summary.render(
                [
                    {"metric": "Config", "value": f"{cfg_state} ({result.get('config_path') or 'none'})"},
                    {"metric": "Streams", "value": streams_s},
                    {"metric": "Scanned", "value": f"days={result.get('days_scanned', 0)} events={result.get('events_scanned', 0)}"},
                    {
                        "metric": "Unclassified",
                        "value": (
                            f"scopes={len(result.get('unclassified_scopes') or ())} "
                            f"dirs={len(result.get('unclassified_dirs') or ())} "
                            f"domains={len(result.get('unclassified_domains') or ())}"
                        ),
                    },
                ]
            )
        ]
        for heading, key, col_k, col_lbl in (
            ("Unclassified Scopes", "unclassified_scopes", "scope", "SCOPE"),
            ("Unclassified Media Dirs", "unclassified_dirs", "dir", "DIRECTORY"),
            ("Unclassified Domains", "unclassified_domains", "domain", "DOMAIN"),
        ):
            rows = list(result.get(key) or ())
            if not rows:
                continue
            tbl = log.TextTable(
                [
                    {"key": col_k, "label": col_lbl, "width": max_width - 14, "align": "left"},
                    {"key": "events", "label": "EVENTS", "width": 8, "align": "right"},
                ],
                title=heading,
                max_width=max_width,
            )
            blocks.append(tbl.render(rows))
        blocks.append("Edit ~/.config/wmc/qs/privacy.json (outside Git) to classify items.")
        return "\n\n".join(blocks)

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register audit-privacy subcommand parser."""
        p = sub.add_parser(
            "audit-privacy",
            help="Audit unclassified scopes, media dirs, and domains across streams.",
        )
        p.add_argument("--stream", action="append", dest="streams", default=None)
        p.add_argument("--scope", action="append", dest="scopes", default=None)
        p.add_argument("--max-days", type=int, default=None, metavar="N")
        p.add_argument("--top", type=int, default=20, metavar="N")
        p.add_argument("--privacy-config", default=None, metavar="PATH")
        p.add_argument("--json", action="store_true", dest="as_json")
        return p

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute audit-privacy CLI command and emit TextTable or JSON."""
        auditor = cls.fromPaths(
            paths=paths, config_path=getattr(args, "privacy_config", None)
        )
        res = auditor.audit(
            streams=getattr(args, "streams", None),
            scopes=getattr(args, "scopes", None),
            max_days=getattr(args, "max_days", None),
            top_n=int(getattr(args, "top", 20) or 20),
        )
        if bool(getattr(args, "as_json", False)):
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(cls.formatReport(res))
        return 0
