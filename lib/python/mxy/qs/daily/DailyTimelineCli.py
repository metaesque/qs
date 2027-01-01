"""CLI orchestration for qs daily cross-stream HTML timeline generation."""

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .DailyHtmlRenderer import DailyHtmlRenderer
from .DayTimelineLoader import DayTimelineLoader
from mxy import qs  # Paths
from mxy.core import log, workspace  # TextTable, AtomicFileWriter
from mxy.qs import privacy, streams  # SensitivityClassifier, HostLayout

_AtomicWriter = getattr(
    workspace.AtomicFileWriter,
    "AtomicFileWriter",
    workspace.AtomicFileWriter,
)


class DailyTimelineCli:
    """Implements qs daily [START [END]] with safe-by-default privacy gating."""

    DEFAULT_MAX_TIER = privacy.SensitivityClassifier.TIER_PERSONAL
    DEFAULT_TZ = streams.HostLayout.DEFAULT_TZ

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register the qs daily subcommand parser with safe defaults."""
        p = sub.add_parser(
            "daily",
            help="Build privacy-gated per-day cross-stream HTML timelines.",
        )
        p.add_argument(
            "start_date",
            nargs="?",
            default=None,
            metavar="START_DATE",
            help="Optional start YYYY-MM-DD (renders single day if END_DATE omitted).",
        )
        p.add_argument(
            "end_date",
            nargs="?",
            default=None,
            metavar="END_DATE",
            help="Optional inclusive end YYYY-MM-DD.",
        )
        p.add_argument(
            "--max-tier",
            choices=privacy.SensitivityClassifier.VALID_FILTERS,
            default=cls.DEFAULT_MAX_TIER,
            help="Maximum privacy tier included (default: personal).",
        )
        p.add_argument(
            "--audience",
            choices=sorted(privacy.SensitivityClassifier.AUDIENCE_PRESETS.keys()),
            default=None,
            help="Audience preset (public, family, trusted, root); non-root uses zero-tombstone HTML.",
        )
        p.add_argument(
            "--facets",
            nargs="+",
            default=None,
            metavar="FACET",
            help="Optional orthogonal facet tags allowed on rendered events.",
        )
        p.add_argument(
            "--out-dir",
            default=None,
            metavar="DIR",
            help="Output directory for YYYY-MM-DD.html and index.html.",
        )
        p.add_argument(
            "--streams",
            nargs="+",
            default=None,
            metavar="STREAM",
            help="Optional stream slugs to include.",
        )
        p.add_argument(
            "--scopes",
            nargs="+",
            default=None,
            metavar="SCOPE",
            help="Optional account or host scopes to include.",
        )
        p.add_argument(
            "--tz",
            default=cls.DEFAULT_TZ,
            metavar="TZ",
            help="IANA timezone for displayed timestamps.",
        )
        p.add_argument(
            "--privacy-config",
            default=None,
            metavar="PATH",
            help="Optional override path for privacy.json rules.",
        )
        p.add_argument("--json", action="store_true", dest="as_json")
        return p

    @classmethod
    def buildTimelines(
        cls,
        paths: Optional[Any] = None,
        *,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        max_tier: str = DEFAULT_MAX_TIER,
        audience: Optional[str] = None,
        allowed_facets: Optional[Sequence[str]] = None,
        out_dir: Optional[str | Path] = None,
        streams_filter: Optional[Sequence[str]] = None,
        scopes_filter: Optional[Sequence[str]] = None,
        tz: str = DEFAULT_TZ,
        config_path: Optional[str | Path] = None,
    ) -> Dict[str, Any]:
        """Load filtered daily events and write HTML pages and index atomically."""
        eff_paths = paths if paths is not None else qs.Paths()
        eff_tz = str(tz or cls.DEFAULT_TZ).strip() or cls.DEFAULT_TZ
        streams.HostLayout.resolveZone(eff_tz)
        eff_max = privacy.SensitivityClassifier.normalizeFilter(max_tier)

        eff_start = str(start_date).strip() if start_date else None
        eff_end = str(end_date).strip() if end_date else eff_start
        if eff_start and eff_end and eff_start > eff_end:
            raise ValueError(
                f"start_date ({eff_start}) must be <= end_date ({eff_end})."
            )

        out_root = (
            Path(out_dir).expanduser().resolve()
            if out_dir is not None
            else eff_paths.dailyDir().resolve()
        )
        out_root.mkdir(parents=True, exist_ok=True)

        loader = DayTimelineLoader(paths=eff_paths, config_path=config_path)
        range_doc = loader.loadRange(
            start_date=eff_start,
            end_date=eff_end,
            max_tier=eff_max,
            audience=audience,
            allowed_facets=allowed_facets,
            streams=streams_filter,
            scopes=scopes_filter,
        )
        zt = bool(range_doc.get("zero_tombstone"))
        dates = list(range_doc["dates"])
        written_rels: List[str] = []
        for idx, ymd in enumerate(dates):
            prev_d = dates[idx - 1] if idx > 0 else None
            next_d = dates[idx + 1] if idx + 1 < len(dates) else None
            day_html = DailyHtmlRenderer.renderDay(
                range_doc["days"][ymd],
                tz=eff_tz,
                prev_date=prev_d,
                next_date=next_d,
                zero_tombstone=zt,
            )
            day_path = out_root / f"{ymd}.html"
            _AtomicWriter.write_text_atomic(day_path, day_html)
            written_rels.append(eff_paths.lexicalRel(day_path))

        idx_path = out_root / "index.html"
        idx_html = DailyHtmlRenderer.renderIndex(
            range_doc, tz=eff_tz, zero_tombstone=zt
        )
        _AtomicWriter.write_text_atomic(idx_path, idx_html)
        idx_rel = eff_paths.lexicalRel(idx_path)
        written_rels.append(idx_rel)

        return {
            "out_dir": str(out_root),
            "out_rel_dir": eff_paths.lexicalRel(out_root),
            "max_tier": range_doc["max_tier"],
            "audience": range_doc.get("audience"),
            "allowed_facets": range_doc.get("allowed_facets"),
            "zero_tombstone": zt,
            "tz": eff_tz,
            "start_date": range_doc["start_date"],
            "end_date": range_doc["end_date"],
            "dates": dates,
            "days_rendered": len(dates),
            "total_visible": int(range_doc["total_visible"]),
            "total_redacted": int(range_doc["total_redacted"]),
            "streams_present": list(range_doc["streams_present"]),
            "index_rel_path": idx_rel,
            "output_rel_paths": written_rels,
        }

    @classmethod
    def formatReport(cls, result: Mapping[str, Any], max_width: int = 80) -> str:
        """Render <=80-column summary table and workspace-relative Output lines."""
        span = (
            f"{result.get('start_date')} .. {result.get('end_date')}"
            if result.get("dates")
            else "none"
        )
        streams_s = ",".join(result.get("streams_present") or ()) or "none"
        tbl = log.TextTable(
            [
                {"key": "metric", "label": "METRIC", "width": 14, "align": "left"},
                {"key": "value", "label": "VALUE", "width": max_width - 18, "align": "left"},
            ],
            title=f"[QS DAILY] max-tier={result.get('max_tier')}",
            max_width=max_width,
        )
        lines: List[str] = [
            tbl.render(
                [
                    {"metric": "Date Span", "value": f"{span} ({result.get('days_rendered', 0)} days)"},
                    {"metric": "Events", "value": f"visible={result.get('total_visible', 0)} hidden={result.get('total_redacted', 0)}"},
                    {"metric": "Streams", "value": streams_s},
                    {"metric": "Timezone", "value": str(result.get("tz") or cls.DEFAULT_TZ)},
                ]
            )
        ]
        rels = list(result.get("output_rel_paths") or ())
        if len(rels) <= 20:
            lines.extend(f"  Output: {r}" for r in rels)
        else:
            samples = ", ".join([*rels[:3], rels[-1]])
            lines.append(
                f"  Output pattern: {result.get('out_rel_dir')}/YYYY-MM-DD.html "
                f"({len(rels)} files; samples: {samples})"
            )
        return "\n".join(lines)

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute qs daily CLI subcommand and emit TextTable or JSON output."""
        res = cls.buildTimelines(
            paths=paths,
            start_date=getattr(args, "start_date", None),
            end_date=getattr(args, "end_date", None),
            max_tier=str(getattr(args, "max_tier", cls.DEFAULT_MAX_TIER) or cls.DEFAULT_MAX_TIER),
            audience=getattr(args, "audience", None),
            allowed_facets=getattr(args, "facets", None),
            out_dir=getattr(args, "out_dir", None),
            streams_filter=getattr(args, "streams", None),
            scopes_filter=getattr(args, "scopes", None),
            tz=str(getattr(args, "tz", cls.DEFAULT_TZ) or cls.DEFAULT_TZ),
            config_path=getattr(args, "privacy_config", None),
        )
        if bool(getattr(args, "as_json", False)):
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(cls.formatReport(res))
        return 0
