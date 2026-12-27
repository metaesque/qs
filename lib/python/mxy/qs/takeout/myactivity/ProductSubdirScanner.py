"""Scanner for Google Takeout My Activity/<Product>/ subdirectories."""

import hashlib
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Set
import unicodedata


class ProductSubdirScanner:
    """Discovers non-Gemini My Activity product folders, formats, and sidecars."""

    MY_ACTIVITY_DIR = "My Activity"
    EXCLUDED_PRODUCTS = frozenset({"gemini apps"})
    JSON_FILENAME = "MyActivity.json"
    HTML_FILENAME = "MyActivity.html"
    MANIFEST_FILENAME = "MyActivity.manifest.json.gz"
    CORE_FILENAMES = frozenset(
        {JSON_FILENAME, HTML_FILENAME, MANIFEST_FILENAME}
    )
    TEMP_SUFFIXES = (".bak", ".tmp", ".part", ".quarantined")
    _SLUG_RX = re.compile(r"[^a-z0-9]+")

    @classmethod
    def isExcluded(cls, product_name: str) -> bool:
        """Return True when product_name matches excluded Gemini Apps folder."""
        cleaned = re.sub(r"\s+", " ", str(product_name or "").strip()).lower()
        return cleaned in cls.EXCLUDED_PRODUCTS

    @classmethod
    def slugFor(cls, product_name: str) -> str:
        """Normalize a product folder name into a deterministic ASCII slug."""
        raw = str(product_name or "").strip()
        norm = unicodedata.normalize("NFKD", raw)
        ascii_only = norm.encode("ascii", "ignore").decode("ascii").lower()
        slug = cls._SLUG_RX.sub("_", ascii_only).strip("_")
        if slug:
            return slug
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
        return f"prod_{digest}"

    @classmethod
    def isSidecar(cls, path: Path) -> bool:
        """Return True when path is a non-hidden loose sidecar file or symlink."""
        name = path.name
        if not name or name.startswith(".") or name in cls.CORE_FILENAMES:
            return False
        if name.endswith(cls.TEMP_SUFFIXES):
            return False
        if path.is_dir() and not path.is_symlink():
            return False
        return path.is_file() or path.is_symlink()

    @classmethod
    def _filterSet(cls, products: Optional[Sequence[str]]) -> Optional[Set[str]]:
        """Build a normalized lookup set of product names and slugs."""
        if not products:
            return None
        wanted: Set[str] = set()
        for item in products:
            token = str(item or "").strip()
            if not token:
                continue
            wanted.add(token.lower())
            wanted.add(cls.slugFor(token))
        return wanted or None

    @classmethod
    def _resolveStreams(
        cls,
        json_p: Optional[Path],
        html_p: Optional[Path],
        manifest_p: Optional[Path],
    ) -> Dict[str, Any]:
        """Resolve primary/secondary stream paths preferring JSON over HTML."""
        if json_p is not None:
            return {
                "primary_path": json_p,
                "primary_format": "json",
                "secondary_path": html_p,
                "secondary_format": "html" if html_p is not None else "",
                "has_both_formats": html_p is not None,
            }
        if html_p is not None:
            return {
                "primary_path": html_p,
                "primary_format": "html",
                "secondary_path": None,
                "secondary_format": "",
                "has_both_formats": False,
            }
        if manifest_p is not None:
            return {
                "primary_path": manifest_p,
                "primary_format": "manifest",
                "secondary_path": None,
                "secondary_format": "",
                "has_both_formats": False,
            }
        return {
            "primary_path": None,
            "primary_format": "",
            "secondary_path": None,
            "secondary_format": "",
            "has_both_formats": False,
        }

    @classmethod
    def scanProductDir(
        cls,
        product_dir: str | Path,
        *,
        account: str = "",
        snapshot_id: str = "",
    ) -> Optional[Dict[str, Any]]:
        """Inspect one My Activity/<Product> dir for streams and sidecars."""
        p_dir = Path(product_dir)
        if not p_dir.is_dir():
            return None
        product_name = p_dir.name
        if cls.isExcluded(product_name):
            return None
        json_p = p_dir / cls.JSON_FILENAME
        html_p = p_dir / cls.HTML_FILENAME
        manifest_p = p_dir / cls.MANIFEST_FILENAME
        eff_json = json_p if json_p.is_file() else None
        eff_html = html_p if html_p.is_file() else None
        eff_manifest = manifest_p if manifest_p.is_file() else None
        sidecars = sorted(
            (c for c in p_dir.iterdir() if cls.isSidecar(c)),
            key=lambda p: p.name,
        )
        if not any((eff_json, eff_html, eff_manifest, sidecars)):
            return None
        streams = cls._resolveStreams(eff_json, eff_html, eff_manifest)
        return {
            "account": str(account or ""),
            "snapshot_id": str(snapshot_id or ""),
            "product_name": product_name,
            "product_slug": cls.slugFor(product_name),
            "product_dir": p_dir,
            "json_path": eff_json,
            "html_path": eff_html,
            "manifest_path": eff_manifest,
            "sidecars": sidecars,
            **streams,
        }

    @classmethod
    def scanMyActivity(
        cls,
        my_activity_dir: str | Path,
        *,
        account: str = "",
        snapshot_id: str = "",
        products: Optional[Sequence[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Scan My Activity/<Product>/ folders excluding Gemini Apps."""
        root = Path(my_activity_dir)
        if not root.is_dir():
            return []
        wanted = cls._filterSet(products)
        targets: List[Dict[str, Any]] = []
        for child in sorted(root.iterdir(), key=lambda p: p.name):
            if not child.is_dir() or child.name.startswith("."):
                continue
            entry = cls.scanProductDir(
                child, account=account, snapshot_id=snapshot_id
            )
            if entry is None:
                continue
            if wanted is not None:
                keys = {
                    entry["product_name"].lower(),
                    entry["product_slug"],
                }
                if not (keys & wanted):
                    continue
            targets.append(entry)
        targets.sort(key=lambda e: (e["product_slug"], e["product_name"]))
        return targets

    @classmethod
    def scanSnapshot(
        cls,
        takeout_dir: str | Path,
        *,
        account: str = "",
        snapshot_id: str = "",
        products: Optional[Sequence[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Scan Takeout/My Activity inside one snapshot Takeout root."""
        return cls.scanMyActivity(
            Path(takeout_dir) / cls.MY_ACTIVITY_DIR,
            account=account,
            snapshot_id=snapshot_id,
            products=products,
        )

    @classmethod
    def scanAccount(
        cls,
        paths: Any,
        account: str,
        *,
        snapshot_ids: Optional[Sequence[str]] = None,
        products: Optional[Sequence[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Discover non-Gemini My Activity targets across account snapshots."""
        snaps = (
            list(snapshot_ids)
            if snapshot_ids is not None
            else list(paths.snapshots(account))
        )
        all_targets: List[Dict[str, Any]] = []
        for snap in snaps:
            t_dir = paths.takeoutDir(account, snap)
            all_targets.extend(
                cls.scanSnapshot(
                    t_dir,
                    account=account,
                    snapshot_id=snap,
                    products=products,
                )
            )
        return all_targets
