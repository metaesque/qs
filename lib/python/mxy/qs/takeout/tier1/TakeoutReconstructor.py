"""O(1)-RAM approximate MyActivity.json and MyActivity.html reconstructor."""

import argparse
import html
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, TextIO, Tuple
import uuid

from .AtomicUnitStore import AtomicUnitStore
from .SnapshotManifestStore import SnapshotManifestStore
from mxy import qs  # Paths
from mxy.qs import takeout  # ActivityCell, HtmlReader

_LT = "\x3c"
_GT = "\x3e"


class TakeoutReconstructor:
    """Streams approximate MyActivity.{json,html} from a snapshot manifest."""

    FORMATS = frozenset({"auto", "json", "html"})
    HTML_DOC_HEAD = (
        _LT + "!DOCTYPE html" + _GT
        + _LT + "html" + _GT
        + _LT + "head" + _GT
        + _LT + 'meta charset="utf-8"' + _GT
        + _LT + "title" + _GT + "My Activity" + _LT + "/title" + _GT
        + _LT + "/head" + _GT
        + _LT + "body" + _GT
        + _LT + 'div class="mdl-grid"' + _GT
        + "\n"
    )
    HTML_DOC_TAIL = (
        _LT + "/div" + _GT + _LT + "/body" + _GT + _LT + "/html" + _GT + "\n"
    )

    @classmethod
    def _normFormat(cls, target_format: str, source_format: str) -> str:
        """Resolve 'auto', 'json', or 'html' against manifest source_format."""
        fmt = str(target_format or "auto").strip().lower()
        if fmt not in cls.FORMATS:
            raise ValueError(
                f"Unsupported format {target_format!r}; expected {sorted(cls.FORMATS)}."
            )
        if fmt == "auto":
            src = str(source_format or "html").strip().lower()
            return "json" if src == "json" else "html"
        return fmt

    @classmethod
    def cellToJsonItem(cls, cell: Any) -> Dict[str, Any]:
        """Project one ActivityCell into a Takeout MyActivity.json object."""
        if getattr(cell, "source_format", "html") == "json":
            item: Dict[str, Any] = {
                "header": cell.header_title,
                "title": cell.json_title,
                "time": cell.json_time,
                "products": list(cell.products),
            }
            if cell.json_subtitles:
                item["subtitles"] = [dict(s) for s in cell.json_subtitles]
            if cell.json_attached_files:
                item["attachedFiles"] = list(cell.json_attached_files)
            if cell.json_safe_html_items:
                item["safeHtmlItem"] = [
                    {"html": seg} for seg in cell.json_safe_html_items
                ]
            if cell.details_urls:
                item["details"] = [{"url": u} for u in cell.details_urls]
            if cell.activity_controls:
                item["activityControls"] = list(cell.activity_controls)
            return item

        plain_body = html.unescape(
            takeout.ActivityCell.TAG_STRIP_RE.sub(" ", cell.body_html)
        )
        title_line = " ".join(plain_body.split())[ : 240]
        approx: Dict[str, Any] = {
            "header": cell.header_title,
            "title": title_line or cell.header_title,
            "time": "",
            "products": list(cell.products),
            "safeHtmlItem": [{"html": cell.body_html}] if cell.body_html else [],
        }
        if cell.details_urls:
            approx["details"] = [{"url": u} for u in cell.details_urls]
        return approx

    @classmethod
    def _buildApproxBody(cls, cell: Any) -> str:
        """Build approximate MDL body HTML from a JSON-sourced ActivityCell."""
        parts: List[str] = []
        if cell.json_title:
            escaped_title = html.escape(cell.json_title).replace(
                "\n", _LT + "br" + _GT
            )
            parts.append(escaped_title)
        for sub in cell.json_subtitles:
            name_val = html.escape(str(sub.get("name") or ""))
            url_val = html.escape(str(sub.get("url") or ""), quote=True)
            if url_val:
                parts.append(
                    f'- {_LT}a href="{url_val}"{_GT}{name_val or url_val}{_LT}/a{_GT}'
                )
            elif name_val:
                parts.append(name_val)
        if cell.json_time:
            parts.append(html.escape(cell.json_time))
        for seg in cell.json_safe_html_items:
            if seg:
                parts.append(str(seg))
        return (_LT + "br" + _GT).join(parts)

    @classmethod
    def _buildApproxCaption(cls, cell: Any) -> str:
        """Build approximate MDL caption HTML from products and details URLs."""
        parts: List[str] = []
        if cell.products:
            prods = (_LT + "br" + _GT).join(
                html.escape(p) for p in cell.products
            )
            parts.append(
                f"{_LT}b{_GT}Products:{_LT}/b{_GT}{_LT}br{_GT}{prods}"
            )
        if cell.details_urls:
            links = (_LT + "br" + _GT).join(
                f'{_LT}a href="{html.escape(u, quote=True)}"{_GT}'
                f"{html.escape(u)}{_LT}/a{_GT}"
                for u in cell.details_urls
            )
            parts.append(
                f"{_LT}b{_GT}Details:{_LT}/b{_GT}{_LT}br{_GT}{links}"
            )
        return (_LT + "br" + _GT).join(parts)

    @classmethod
    def cellToHtmlCard(cls, cell: Any) -> str:
        """Render one ActivityCell into an MDL outer-cell HTML card string."""
        ac = takeout.ActivityCell
        if getattr(cell, "source_format", "html") == "html":
            body_html = cell.body_html
            right_html = cell.right_cell_html
            caption_html = cell.caption_html
        else:
            body_html = cls._buildApproxBody(cell)
            right_html = ""
            caption_html = cls._buildApproxCaption(cell)

        hdr = html.escape(cell.header_title)
        return (
            takeout.HtmlReader.OUTER_CELL_MARKER
            + _LT + 'div class="mdl-grid"' + _GT
            + ac.HEADER_CELL_MARKER
            + _LT + 'p class="mdl-typography--title"' + _GT
            + hdr
            + _LT + "/p" + _GT
            + _LT + "/div" + _GT
            + ac.BODY_CELL_MARKER
            + body_html
            + ac.RIGHT_CELL_MARKER
            + right_html
            + ac.CAPTION_CELL_MARKER
            + caption_html
            + ac.CELL_CLOSE_TRIPLE
            + "\n"
        )

    @classmethod
    def streamToWriter(
        cls,
        manifest_path: str | Path,
        unit_store: AtomicUnitStore,
        writer: Optional[TextIO],
        target_format: str = "auto",
    ) -> Dict[str, Any]:
        """Stream reconstructed Takeout records to writer in O(1) RAM."""
        manifest = SnapshotManifestStore.readManifest(manifest_path)
        ordered = [
            str(h).strip().lower() for h in manifest["ordered_cell_sha256s"]
        ]
        expected_count = int(manifest.get("cell_count", len(ordered)))
        eff_fmt = cls._normFormat(
            target_format, str(manifest.get("source_format") or "html")
        )

        bytes_written = 0
        emitted = 0
        if writer is not None:
            head = "[\n" if eff_fmt == "json" else cls.HTML_DOC_HEAD
            writer.write(head)
            bytes_written += len(head.encode("utf-8"))

        for idx, sha in enumerate(ordered):
            rec = unit_store.getUnit(sha)
            if rec is None:
                raise KeyError(
                    f"Missing content_sha256 {sha} in unit_store during reconstruction."
                )
            cell = takeout.ActivityCell.fromRecordDict(rec, cell_index=idx)
            if eff_fmt == "json":
                chunk = json.dumps(cls.cellToJsonItem(cell), ensure_ascii=False)
                if idx > 0:
                    chunk = ",\n" + chunk
            else:
                chunk = cls.cellToHtmlCard(cell)
            if writer is not None:
                writer.write(chunk)
                bytes_written += len(chunk.encode("utf-8"))
            emitted += 1

        if writer is not None:
            tail = "\n]\n" if eff_fmt == "json" else cls.HTML_DOC_TAIL
            writer.write(tail)
            bytes_written += len(tail.encode("utf-8"))

        if emitted != len(ordered) or emitted != expected_count:
            raise RuntimeError(
                f"Reconstruction count parity failed: emitted={emitted}, "
                f"manifest={expected_count}."
            )
        return {
            "manifest_path": str(Path(manifest_path)),
            "snapshot_id": str(manifest.get("snapshot_id") or ""),
            "source_format": str(manifest.get("source_format") or "html"),
            "output_format": eff_fmt,
            "emitted_count": emitted,
            "expected_count": expected_count,
            "parity_ok": True,
            "bytes_written": bytes_written,
        }

    @classmethod
    def reconstruct(
        cls,
        manifest_path: str | Path,
        stream_cas_dir: str | Path,
        output_path: Optional[str | Path] = None,
        target_format: str = "auto",
        verify_only: bool = False,
    ) -> Dict[str, Any]:
        """Reconstruct MyActivity.{json,html} atomically or verify in O(1) RAM."""
        m_path = Path(manifest_path).expanduser().resolve()
        unit_store = AtomicUnitStore(stream_cas_dir)
        manifest = SnapshotManifestStore.readManifest(m_path)
        eff_fmt = cls._normFormat(
            target_format, str(manifest.get("source_format") or "html")
        )

        if verify_only:
            res = cls.streamToWriter(
                m_path, unit_store, writer=None, target_format=eff_fmt
            )
            res["verify_only"] = True
            res["output_path"] = None
            return res

        default_name = (
            "MyActivity.reconstructed.json"
            if eff_fmt == "json"
            else "MyActivity.reconstructed.html"
        )
        out_p = (
            Path(output_path).expanduser().resolve()
            if output_path is not None
            else (m_path.parent / default_name)
        )
        out_p.parent.mkdir(parents=True, exist_ok=True)
        tmp_p = (
            out_p.parent
            / f".reconstruct_tmp_{os.getpid()}_{uuid.uuid4().hex[ : 8]}"
        )
        try:
            with tmp_p.open("w", encoding="utf-8") as fh:
                res = cls.streamToWriter(
                    m_path, unit_store, writer=fh, target_format=eff_fmt
                )
            os.replace(tmp_p, out_p)
        finally:
            if tmp_p.exists():
                tmp_p.unlink()

        res["verify_only"] = False
        res["output_path"] = str(out_p)
        return res

    @classmethod
    def resolveManifest(
        cls,
        paths: Any,
        account: Optional[str] = None,
        snapshot: str = "latest",
        stream: Optional[str] = None,
    ) -> Tuple[str, str, Path]:
        """Resolve (account, snapshot_id, manifest_path) from qs.Paths."""
        _ = str(stream or paths.STREAM_GEMINI)
        eff_account = str(account or "").strip()
        if not eff_account:
            accounts = paths.accounts()
            if len(accounts) == 1:
                eff_account = accounts[0]
            elif not accounts:
                raise ValueError(
                    "No accounts found under qs/data/account/; pass --account."
                )
            else:
                raise ValueError(
                    f"Multiple accounts found ({', '.join(accounts)}); pass --account."
                )

        snaps = paths.snapshots(eff_account)
        if not snaps:
            raise FileNotFoundError(
                f"No snapshots discovered for account {eff_account!r}."
            )
        req_snap = str(snapshot or "latest").strip()
        if req_snap.lower() == "latest":
            with_manifest = [
                s
                for s in snaps
                if (
                    paths.geminiDir(eff_account, s)
                    / SnapshotManifestStore.MANIFEST_FILENAME
                ).is_file()
            ]
            if not with_manifest:
                raise FileNotFoundError(
                    f"No compacted MyActivity.manifest.json.gz found for {eff_account!r}."
                )
            eff_snap = with_manifest[-1]
        else:
            eff_snap = req_snap

        m_path = (
            paths.geminiDir(eff_account, eff_snap)
            / SnapshotManifestStore.MANIFEST_FILENAME
        )
        if not m_path.is_file():
            raise FileNotFoundError(f"Snapshot manifest not found: {m_path}")
        return eff_account, eff_snap, m_path

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD reconstruct-takeout subcommand on qs_takeout.py."""
        p_rec = sub.add_parser(
            "reconstruct-takeout",
            help="Stream approximate MyActivity.{json,html} from a snapshot manifest.",
        )
        p_rec.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_rec.add_argument(
            "-s",
            "--snapshot",
            default="latest",
            metavar="ID",
            help="Snapshot ID or 'latest' (default: latest).",
        )
        p_rec.add_argument(
            "-f",
            "--format",
            dest="target_format",
            choices=("auto", "json", "html"),
            default="auto",
            help="Target output format: auto, json, or html.",
        )
        p_rec.add_argument("-o", "--output", default=None, metavar="PATH")
        p_rec.add_argument(
            "--verify-only",
            action="store_true",
            help="Stream and verify manifest count parity without writing output.",
        )
        p_rec.add_argument("--json", action="store_true", dest="as_json")
        return p_rec

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute reconstruct-takeout CLI subcommand and emit Output receipts."""
        eff_paths = paths if paths is not None else qs.Paths()
        account, snap_id, m_path = cls.resolveManifest(
            eff_paths,
            account=getattr(args, "account", None),
            snapshot=str(getattr(args, "snapshot", "latest") or "latest"),
        )
        cas_dir = eff_paths.streamCasDir(eff_paths.STREAM_GEMINI)
        res = cls.reconstruct(
            manifest_path=m_path,
            stream_cas_dir=cas_dir,
            output_path=getattr(args, "output", None),
            target_format=str(getattr(args, "target_format", "auto") or "auto"),
            verify_only=bool(getattr(args, "verify_only", False)),
        )
        res["account"] = account
        res["snapshot_id"] = snap_id
        if res["output_path"]:
            res["output_rel_path"] = eff_paths.lexicalRel(res["output_path"])
        if bool(getattr(args, "as_json", False)):
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0

        tag = "[RECONSTRUCT VERIFY]" if res["verify_only"] else "[RECONSTRUCT]"
        print(
            f"{tag} Account={account} | Snapshot={snap_id} | "
            f"Format={res['output_format']} | Records={res['emitted_count']}/{res['expected_count']} | "
            f"Bytes={res['bytes_written'] :,} | Parity=OK"
        )
        if res.get("output_rel_path"):
            print(f"  Output: {res['output_rel_path']}")
        return 0
