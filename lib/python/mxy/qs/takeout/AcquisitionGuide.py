"""Concise and detailed (-V) acquisition checklists for qs get <stream>..."""

from typing import Any, Dict, List, Mapping, Optional, Sequence

from .TakeoutCatalog import TakeoutCatalog


class AcquisitionGuide:
    """Renders step-by-step data acquisition guides for Takeout and host streams."""

    TAKEOUT_URL = "https://takeout.google.com/"

    HOST_GUIDES: Dict[str, Dict[str, Any]] = {
        "bash": {
            "title": "MetaQS Bash History (host stream)",
            "collector": "qs/lib/bash/metaqs.sh",
            "raw_path": "qs/data/raw/host/<host>/bash/<shell>/YYYY-MM.jsonl",
            "steps": (
                "Source qs/lib/bash/metaqs.sh from ~/.bashrc on each Linux/macOS host.",
                "Sync or symlink host logs under qs/data/raw/host/<host>/bash/.",
                "Run: qs stream build bash",
            ),
        },
        "emacs": {
            "title": "MetaQS Emacs Buffer-Switch Dwell (host stream)",
            "collector": "qs/lib/emacs/metaqs.el",
            "raw_path": "qs/data/raw/host/<host>/emacs/YYYY-MM.jsonl",
            "steps": (
                "Load qs/lib/emacs/metaqs.el from ~/.emacs.d/init.el.",
                "Sync or symlink host logs under qs/data/raw/host/<host>/emacs/.",
                "Run: qs stream build emacs",
            ),
        },
        "chrome": {
            "title": "Multi-Profile Chrome Form-Feed History Logs (qchrome)",
            "collector": "qchrome history all",
            "raw_path": "qs/data/raw/chrome/<profile>/log-<YYYYMMDD>T<HHMMSS>Z.txt",
            "steps": (
                "Run 'qchrome history all' (or 'qs get chrome --run' when qchrome is on PATH).",
                "Symlink or sync all 27 Chrome profile log-*.txt dirs under qs/data/raw/chrome/<profile>/.",
                "Optionally export Chrome via Google Takeout (checkbox: Chrome).",
                "Run: qs stream build chrome",
            ),
        },
        "vlc": {
            "title": "Local VLC Playback Telemetry (host stream)",
            "collector": "vlc.log wrapper",
            "raw_path": "qs/data/raw/vlc (or qs/data/raw/host/<host>/vlc.log)",
            "steps": (
                "Ensure your VLC wrapper appends playback lines to vlc.log.",
                "Symlink or sync vlc.log[.gz] under qs/data/raw/vlc/ (or qs/data/raw/host/<host>/).",
                "Run: qs stream build vlc",
            ),
        },
        "org": {
            "title": "Emacs Org-mode Journals & Clock Tables (host stream)",
            "collector": "Org files",
            "raw_path": "qs/data/raw/host/<host>/org/",
            "steps": (
                "Symlink or sync daily Org journals into qs/data/raw/host/<host>/org/.",
                "Run: qs stream build org",
            ),
        },
        "hostmon": {
            "title": "Host CPU, Process, and Network Telemetry (host stream)",
            "collector": "hostmon collector",
            "raw_path": "qs/data/raw/host/<host>/hostmon/",
            "steps": (
                "Deposit per-host telemetry JSONL under qs/data/raw/host/<host>/hostmon/.",
                "Run: qs stream build hostmon",
            ),
        },
    }

    MANUAL_ACCOUNT_GUIDES: Dict[str, Dict[str, Any]] = {
        "amazon": {
            "title": "Amazon Order & Digital History (account stream)",
            "raw_path": "qs/data/account/<account>/amazon/",
            "steps": (
                "Request Your Data from Amazon Privacy Central (Orders + Digital).",
                "Unpack CSV/JSON files into qs/data/account/<account>/amazon/.",
                "Run: qs stream build amazon",
            ),
        },
        "netflix": {
            "title": "Netflix Viewing Activity CSV (account stream)",
            "raw_path": "qs/data/account/<account>/netflix/",
            "steps": (
                "Open Netflix Account -> Viewing Activity -> Download all (CSV).",
                "Place NetflixViewingHistory.csv in qs/data/account/<account>/netflix/.",
                "Run: qs stream build netflix",
            ),
        },
        "books": {
            "title": "Reading History (Kindle/Goodreads/Audible)",
            "raw_path": "qs/data/account/<account>/books/",
            "steps": (
                "Export Goodreads CSV or Kindle/Audible history archives.",
                "Place exports in qs/data/account/<account>/books/.",
                "Run: qs stream build books",
            ),
        },
        "fitbit": {
            "title": "Legacy Fitbit Device Archive (distinct from Takeout Google Health)",
            "raw_path": "qs/data/account/<account>/<snap>/Takeout/Fitbit/",
            "steps": (
                "Export Fitbit archive (or Google Health Takeout with data-id=fitbit).",
                "Note: Takeout Google Health maps to stream health; legacy Fitbit device exports stay in stream fitbit.",
                "Run: qs get takeout",
            ),
        },
    }

    @classmethod
    def _serviceNotes(cls, services: Sequence[Mapping[str, Any]]) -> List[str]:
        """Collect stream-specific export notes for selected Takeout services."""
        ids = {str(s["data_id"]) for s in services}
        notes: List[str] = []
        if "my_activity" in ids or "gemini" in ids:
            notes.append(
                "My Activity format: click Multiple formats and select JSON "
                "(millisecond UTC timestamps) instead of HTML when available."
            )
        if "fitbit" in ids:
            notes.append(
                "Wearables note: Takeout checkbox Google Health (data-id=fitbit) "
                "maps to stream health; legacy Fitbit device archives stay in stream fitbit."
            )
        if "hangouts_chat" in ids:
            notes.append(
                "Google Chat: Takeout/Google Chat/{Groups,Users} messages.json, "
                "group_info.json, user_info.json, and File-* attachments unpack automatically."
            )
        if "gmail" in ids:
            notes.append(
                "Mail: Takeout/Mail/*.mbox streams in O(1) RAM with CAS attachment dedup."
            )
        return notes

    @classmethod
    def _renderTakeoutBlock(
        cls,
        services: Sequence[Mapping[str, Any]],
        verbosity: int = 0,
        account: Optional[str] = None,
    ) -> str:
        """Render concise or detailed (-V) Google Takeout acquisition steps."""
        acct_lbl = str(account or "<account>").strip() or "<account>"
        names = list(dict.fromkeys(str(s["name"]) for s in services))
        checkbox_list = ", ".join(names)
        lines: List[str] = [
            f"=== Google Takeout Acquisition Guide ({len(services)} service(s)) ===",
            f"  Target checkboxes : {checkbox_list}",
        ]
        if verbosity >= 1:
            detail_rows = [
                f"{s['name']} [data-id={s['data_id']}, tier={s['tier']}, stream={s['stream']}]"
                for s in services
            ]
            lines.append("  Services          : " + "; ".join(detail_rows))
        lines.extend(
            [
                "",
                f"1. Open {cls.TAKEOUT_URL} (use /u/N, e.g. /u/0 or /u/1, to switch to {acct_lbl}).",
                "2. Click Deselect all at the top of the product list.",
                f"3. Select checkbox(es): {checkbox_list}.",
                "4. Click Next step -> Destination: Send download link via email.",
                "5. Frequency: Export once | File type: .tgz | File size: 50 GB.",
                "6. Click Create export, download archive(s) to ~/Downloads/.",
                f"7. Run: qs get takeout --account {acct_lbl}",
            ]
        )
        if verbosity >= 1:
            lines.append("")
            lines.append("Detailed Notes:")
            lines.append(
                "  - Multi-part exports (takeout-YYYYMMDDTHHMMSSZ-001.tgz, -002.tgz, ...) "
                "are grouped automatically by snapshot timestamp."
            )
            for note in cls._serviceNotes(services):
                lines.append(f"  - {note}")
            streams_uniq = sorted({str(s["stream"]) for s in services})
            lines.append(
                f"  - Rebuild Tier-2 ledgers afterward: qs stream build {' '.join(streams_uniq)}"
            )
        return "\n".join(lines)

    @classmethod
    def _renderLocalBlock(
        cls, slug: str, spec: Mapping[str, Any], verbosity: int = 0
    ) -> str:
        """Render acquisition guide for a local host or non-Takeout stream."""
        lines: List[str] = [
            f"=== {spec['title']} ({slug}) ===",
            f"  Tier-0 path : {spec['raw_path']}",
        ]
        if verbosity >= 1 and spec.get("collector"):
            lines.append(f"  Collector   : {spec['collector']}")
        lines.append("")
        for idx, step in enumerate(spec.get("steps") or (), start=1):
            lines.append(f"{idx}. {step}")
        return "\n".join(lines)

    @classmethod
    def renderOverview(cls, verbosity: int = 0) -> str:
        """Render top-level qs get overview when no stream argument is passed."""
        active = TakeoutCatalog.activeServices()
        lines: List[str] = [
            "=== QS Data Acquisition Guide (qs get) ===",
            "  Unpack ~/Downloads Takeout archives : qs get takeout [--account ACCT]",
            "  Guide for specific stream(s)        : qs get gmail gchat gemini [-V]",
            "  Guide for local host stream(s)      : qs get bash emacs chrome vlc",
            "",
            "Active Google Takeout Priority Tiers (A/B/C = 26 of 60 services):",
        ]
        for row in TakeoutCatalog.tierSummary():
            lines.append(f"  Tier {row['tier']} ({row['count']:2d}): {row['label']}")
        if verbosity >= 1:
            lines.append("")
            lines.append(TakeoutCatalog.formatTable(active, title="[ACTIVE TAKEOUT SERVICES]"))
        return "\n".join(lines)

    @classmethod
    def renderGuide(
        cls,
        targets: Sequence[str] = (),
        *,
        verbosity: int = 0,
        account: Optional[str] = None,
    ) -> str:
        """Render acquisition instructions for one or more stream or service names."""
        cleaned = [str(t or "").strip() for t in targets if str(t or "").strip()]
        if not cleaned:
            return cls.renderOverview(verbosity=verbosity)

        takeout_svcs: List[Dict[str, Any]] = []
        seen_ids = set()
        local_blocks: List[str] = []
        unknown: List[str] = []

        for tok in cleaned:
            low = tok.lower()
            matched_any = False
            if low in cls.HOST_GUIDES:
                local_blocks.append(
                    cls._renderLocalBlock(low, cls.HOST_GUIDES[low], verbosity=verbosity)
                )
                matched_any = True
            if low in cls.MANUAL_ACCOUNT_GUIDES:
                local_blocks.append(
                    cls._renderLocalBlock(
                        low, cls.MANUAL_ACCOUNT_GUIDES[low], verbosity=verbosity
                    )
                )
                matched_any = True
            tko_hits = TakeoutCatalog.resolve(tok)
            if tko_hits:
                matched_any = True
                for svc in tko_hits:
                    if svc["data_id"] not in seen_ids:
                        seen_ids.add(svc["data_id"])
                        takeout_svcs.append(svc)
            if not matched_any:
                unknown.append(tok)

        if unknown:
            raise ValueError(
                f"Unknown stream or Takeout service: {', '.join(unknown)}. "
                "Run 'qs get' to view available streams or 'qs get catalog'."
            )

        blocks: List[str] = []
        if takeout_svcs:
            blocks.append(
                cls._renderTakeoutBlock(
                    takeout_svcs, verbosity=verbosity, account=account
                )
            )
        blocks.extend(local_blocks)
        return "\n\n".join(blocks)
