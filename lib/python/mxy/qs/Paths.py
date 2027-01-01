"""Zero-CWD workspace, snapshot, CAS, and Tier-2 path resolver for mxy.qs."""

import os
from pathlib import Path
from typing import List, Mapping, Optional

from mxy.core import workspace

_BasePaths = getattr(
    workspace.BaseWorkspacePaths,
    "BaseWorkspacePaths",
    workspace.BaseWorkspacePaths,
)


class Paths(_BasePaths):
    """Resolves qs directories, Takeout snapshots, CAS gateway, and Tier-2 paths."""

    ENV_CAS_ARCHIVE_ROOT = "WMC_CAS_ARCHIVE_ROOT"
    ENV_EXTERNAL_DRIVE = "EXTERNAL_DRIVE_PATH"
    ENV_PRIVACY_CONFIG = "WMC_QS_PRIVACY_CONFIG"
    DAILY_DIR = "daily"
    DEFAULT_ARCHIVE_SUBDIR = "cas_archive"
    LOCAL_CAS_SUBDIR = "local_cas_archive"
    TIER0_RAW_DIR = "raw"
    TIER0_HOST_SUBDIR = "host"
    TIER1_CAS_DIR = "stream_cas"
    TIER2_DIR = "stream"
    LEGACY_TIER2_DIR = "intermediary"
    LEGACY_STREAM_GEMINI = "gemini_apps"
    STREAM_GEMINI = "gemini"
    STREAM_ALIASES = {"gemini_apps": "gemini"}

    def __init__(
        self,
        projects_root: Optional[str | Path] = None,
        explicit_data_dir: Optional[str | Path] = None,
        archive_root: Optional[str | Path] = None,
        environ: Optional[Mapping[str, str]] = None,
        *,
        projectsRoot: Optional[str | Path] = None,
        dataDir: Optional[str | Path] = None,
        archiveRoot: Optional[str | Path] = None,
    ) -> None:
        """Anchor qs workspace and external CAS paths without Path.cwd()."""
        eff_projects = projectsRoot if projectsRoot is not None else projects_root
        eff_data = dataDir if dataDir is not None else explicit_data_dir
        eff_archive = archiveRoot if archiveRoot is not None else archive_root
        super().__init__(
            anchor_file=__file__,
            projects_root=eff_projects,
            project_name="qs",
        )
        self._explicit_data_dir: Optional[Path] = (
            Path(eff_data).expanduser().resolve() if eff_data is not None else None
        )
        self._explicit_archive_root: Optional[Path] = (
            Path(eff_archive).expanduser().resolve()
            if eff_archive is not None
            else None
        )
        self._environ: Mapping[str, str] = (
            environ if environ is not None else os.environ
        )

    @staticmethod
    def _validateToken(raw_token: str, label: str) -> str:
        """Validate one non-traversing path segment."""
        cleaned = str(raw_token or "").strip()
        if (
            not cleaned
            or cleaned in (".", "..")
            or "/" in cleaned
            or "\\" in cleaned
            or "\x00" in cleaned
        ):
            raise ValueError(f"Invalid {label} segment: {raw_token!r}")
        return cleaned

    @staticmethod
    def _lexicalPath(raw_path: str | Path) -> Path:
        """Resolve parent dirs while keeping leaf symlink un-dereferenced."""
        expanded = Path(raw_path).expanduser()
        if not expanded.name:
            return expanded.resolve()
        return expanded.parent.resolve() / expanded.name

    @staticmethod
    def _isMountAvailable(candidate: Path) -> bool:
        """Return True if candidate or its parent volume mount is present."""
        if candidate.exists():
            return True
        parts = candidate.parts
        if len(parts) >= 3 and parts[0] == "/" and parts[1] in ("Volumes", "mnt", "media"):
            mount_root = Path("/") / parts[1] / parts[2]
            return mount_root.is_dir()
        return candidate.parent.is_dir()

    def lexicalRel(self, target: str | Path) -> str:
        """Format target relative to projects_root keeping leaf symlinks."""
        lex = self._lexicalPath(target)
        try:
            return lex.relative_to(self.projects_root).as_posix()
        except ValueError:
            return str(lex)

    def dataDir(self) -> Path:
        """Return active qs/data root directory."""
        if self._explicit_data_dir is not None:
            return self._explicit_data_dir
        return self.project_root / "data"

    def docsDir(self) -> Path:
        """Return qs/docs governance directory."""
        return self.project_root / "docs"

    def binDir(self) -> Path:
        """Return qs/bin executable CLI directory."""
        return self.project_root / "bin"

    def _archiveGateway(self) -> Path:
        """Return lexical path for the qs/data/archive symlink gateway."""
        return self.dataDir().resolve() / "archive"

    def _localCasDir(self) -> Path:
        """Return gitignored fallback CAS dir under qs/data/local_cas_archive."""
        return self.dataDir().resolve() / self.LOCAL_CAS_SUBDIR

    def casRoot(self) -> Path:
        """Resolve physical CAS directory with local fallback when unmounted."""
        if self._explicit_archive_root is not None:
            return (
                self._explicit_archive_root
                if self._isMountAvailable(self._explicit_archive_root)
                else self._localCasDir()
            )
        if self._environ.get(self.ENV_CAS_ARCHIVE_ROOT):
            env_cand = Path(self._environ[self.ENV_CAS_ARCHIVE_ROOT]).expanduser()
            return (
                env_cand.resolve()
                if self._isMountAvailable(env_cand)
                else self._localCasDir()
            )
        if self._environ.get(self.ENV_EXTERNAL_DRIVE):
            ext_drive = Path(self._environ[self.ENV_EXTERNAL_DRIVE]).expanduser()
            if ext_drive.is_dir():
                return ext_drive.resolve() / self.DEFAULT_ARCHIVE_SUBDIR
            return self._localCasDir()
        ext_default = (
            self.projects_root.parent.parent.parent
            / "external"
            / "metaclaw"
            / self.DEFAULT_ARCHIVE_SUBDIR
        )
        return ext_default if ext_default.parent.is_dir() else self._localCasDir()

    def _accountsRoot(self) -> Path:
        """Return qs/data/account root directory."""
        return self.dataDir() / "account"

    def accountDir(self, account: str) -> Path:
        """Return qs/data/account/{account} directory."""
        acct = self._validateToken(account, "account")
        return self._accountsRoot() / acct

    def accounts(self) -> List[str]:
        """Return sorted account directory names under qs/data/account/."""
        root = self._accountsRoot()
        if not root.is_dir():
            return []
        return sorted(
            p.name
            for p in root.iterdir()
            if p.is_dir() and not p.name.startswith((".", "_"))
        )

    def snapshotDir(self, account: str, snap: str) -> Path:
        """Return qs/data/account/{account}/{snap} directory."""
        clean_snap = self._validateToken(snap, "snapshot_id")
        return self.accountDir(account) / clean_snap

    def snapshots(self, account: str) -> List[str]:
        """Return sorted snapshot IDs under account containing Takeout."""
        acct_dir = self.accountDir(account)
        if not acct_dir.is_dir():
            return []
        found: List[str] = []
        for child in sorted(acct_dir.iterdir(), key=lambda p: p.name):
            if not child.is_dir() or child.name.startswith((".", "_")):
                continue
            if (child / "Takeout").is_dir():
                found.append(child.name)
        return found

    def takeoutDir(self, account: str, snap: str) -> Path:
        """Return {snapshot_dir}/Takeout root directory."""
        return self.snapshotDir(account, snap) / "Takeout"

    def geminiDir(self, account: str, snap: str) -> Path:
        """Return {snapshot_dir}/Takeout/My Activity/Gemini Apps directory."""
        return self.takeoutDir(account, snap) / "My Activity" / "Gemini Apps"

    def _aiModeDir(self, account: str, snap: str) -> Path:
        """Return {snapshot_dir}/Takeout/My Activity/AI Mode directory."""
        return self.takeoutDir(account, snap) / "My Activity" / "AI Mode"

    def streamCasDir(self, stream: Optional[str] = None) -> Path:
        """Return Tier-1 record-CAS dir (qs/data/stream_cas[/{stream}])."""
        base = self.dataDir() / self.TIER1_CAS_DIR
        if stream is None:
            return base
        return base / self._canonicalStream(stream)

    def _interRootDir(self) -> Path:
        """Return Tier-2 stream root directory (delegating to _streamRootDir)."""
        return self._streamRootDir()

    def interStreamDir(
        self, stream: str, account: Optional[str] = None
    ) -> Path:
        """Return Tier-2 stream dir (legacy alias delegating to _streamDir)."""
        return self._streamDir(stream, account)

    def chatMirrorsDir(self, account: Optional[str] = None) -> Path:
        """Return UTF-8 Markdown chat mirror dir under canonical Gemini stream."""
        return self._streamDir(self.STREAM_GEMINI, account) / "mirrors"

    def _bundlesDir(self) -> Path:
        """Return qs/data/bundles output directory."""
        return self.dataDir() / "bundles"

    def _analysisRootDir(self) -> Path:
        """Return qs/data/analysis root directory."""
        return self.dataDir() / "analysis"

    def chatAnalysisDir(self, chat: str) -> Path:
        """Return qs/data/analysis/{chat} directory for normalized chat ID."""
        clean_id = self._validateToken(chat, "chat_id").lower()
        return self._analysisRootDir() / clean_id

    def _memoryDir(self) -> Path:
        """Return qs/data/memory root directory."""
        return self.dataDir() / "memory"

    def _memoriesPath(self) -> Path:
        """Return canonical qs/data/memory/memories.jsonl ledger path."""
        return self._memoryDir() / "memories.jsonl"

    def _memoryMdPath(self) -> Path:
        """Return compiled zero-backtick qs/data/memory/MEMORY.md path."""
        return self._memoryDir() / "MEMORY.md"

    def _storiesMdPath(self) -> Path:
        """Return compiled qs/data/memory/STORIES_INDEX.md path."""
        return self._memoryDir() / "STORIES_INDEX.md"

    def _twinDir(self) -> Path:
        """Return qs/data/memory/story_weaver Digital Twin directory."""
        return self._memoryDir() / "story_weaver"

    def _webDir(self) -> Path:
        """Return qs/web static portal asset directory."""
        return self.project_root / "web"

    def _portalBundleDir(self) -> Path:
        """Return qs/data/portal_bundle staging directory."""
        return self.dataDir() / "portal_bundle"

    def _chatsMdPath(self) -> Path:
        """Return config/local/WORKSPACE_CHATS.md when shadow exists, else root."""
        local_cfg = self.projects_root / "config" / "local"
        if local_cfg.is_dir():
            return local_cfg / "WORKSPACE_CHATS.md"
        return self.projects_root / "WORKSPACE_CHATS.md"

    def _legacyLexicalRel(self, target_path: str | Path) -> str:
        """Forward legacy format_lexical_rel calls to lexicalRel."""
        return self.lexicalRel(target_path)

    def _legacySnapshotDir(self, account: str, snapshot_id: str) -> Path:
        """Forward legacy snapshot_dir calls to snapshotDir."""
        return self.snapshotDir(account, snapshot_id)

    def _legacyTakeoutDir(self, account: str, snapshot_id: str) -> Path:
        """Forward legacy takeout_dir calls to takeoutDir."""
        return self.takeoutDir(account, snapshot_id)

    def _legacyGeminiDir(self, account: str, snapshot_id: str) -> Path:
        """Forward legacy gemini_apps_activity_dir calls to geminiDir."""
        return self.geminiDir(account, snapshot_id)

    def _legacyAiModeDir(self, account: str, snapshot_id: str) -> Path:
        """Forward legacy ai_mode_activity_dir calls to aiModeDir."""
        return self._aiModeDir(account, snapshot_id)

    def _legacyStreamCasDir(self, stream_name: Optional[str] = None) -> Path:
        """Forward legacy stream_cas_dir calls to streamCasDir."""
        return self.streamCasDir(stream_name)

    def _legacyInterStreamDir(
        self, stream_name: str, account: Optional[str] = None
    ) -> Path:
        """Forward legacy intermediary_stream_dir calls to interStreamDir."""
        return self.interStreamDir(stream_name, account=account)

    def _legacyChatAnalysisDir(self, chat_id: str) -> Path:
        """Forward legacy chat_analysis_dir calls to chatAnalysisDir."""
        return self.chatAnalysisDir(chat_id)

    @classmethod
    def _canonicalStream(cls, stream: str) -> str:
        """Validate and canonicalize a stream slug via STREAM_ALIASES."""
        clean = cls._validateToken(stream, "stream_name")
        low = clean.lower()
        if low == cls.LEGACY_STREAM_GEMINI:
            return cls.STREAM_GEMINI
        return cls.STREAM_ALIASES.get(low, clean)

    def _rawDir(self, stream: Optional[str] = None) -> Path:
        """Return Tier-0 raw dir (qs/data/raw[/{stream}]) without mkdir."""
        base = self.dataDir() / self.TIER0_RAW_DIR
        if stream is None or not str(stream).strip():
            return base
        return base / self._canonicalStream(stream)

    def _rawHostDir(self, host: Optional[str] = None) -> Path:
        """Return Tier-0 host raw dir (qs/data/raw/host[/{host}]) without mkdir."""
        base = self.dataDir() / self.TIER0_RAW_DIR / self.TIER0_HOST_SUBDIR
        if host is None or not str(host).strip():
            return base
        return base / self._validateToken(host, "host")

    def _streamRootDir(self) -> Path:
        """Return Tier-2 stream root directory (qs/data/{TIER2_DIR})."""
        return self.dataDir() / self.TIER2_DIR

    def _streamDir(self, stream: str, scope: Optional[str] = None) -> Path:
        """Return Tier-2 qs/data/{TIER2_DIR}/{stream}[/{scope}] directory."""
        clean_stream = self._canonicalStream(stream)
        base = self._streamRootDir() / clean_stream
        if scope is None or not str(scope).strip():
            return base
        return base / self._validateToken(scope, "scope")

    def _streamScopes(self, stream: str) -> List[str]:
        """Return sorted scope subdirectory names under Tier-2 stream dir."""
        root = self._streamDir(stream)
        if not root.is_dir():
            return []
        return sorted(
            p.name
            for p in root.iterdir()
            if p.is_dir() and not p.name.startswith((".", "_"))
        )

    def _dailyDir(self) -> Path:
        """Return generated daily HTML timeline root (qs/data/daily)."""
        return self.dataDir() / self.DAILY_DIR

    def _privacyConfigPath(self) -> Path:
        """Return git-isolated privacy rules path outside the repository."""
        override = str(self._environ.get(self.ENV_PRIVACY_CONFIG) or "").strip()
        if override:
            return Path(override).expanduser().resolve()
        mxy_root = str(self._environ.get("METAXY_ROOT") or "").strip()
        if mxy_root:
            return (
                Path(mxy_root).expanduser() / "local" / "qs" / "privacy.json"
            ).resolve()
        env_home = str(self._environ.get("HOME") or "").strip()
        home_dir = Path(env_home).expanduser() if env_home else Path.home()
        return (home_dir / ".config" / "wmc" / "qs" / "privacy.json").resolve()

    dailyDir = _dailyDir
    privacyConfigPath = _privacyConfigPath

    canonicalStream = _canonicalStream
    rawDir = _rawDir
    rawHostDir = _rawHostDir
    streamRootDir = _streamRootDir
    streamDir = _streamDir
    streamScopes = _streamScopes


for _alias, _target in (
    ("archiveGateway", "_archiveGateway"),
    ("localCasDir", "_localCasDir"),
    ("accountsRoot", "_accountsRoot"),
    ("aiModeDir", "_aiModeDir"),
    ("interRootDir", "_interRootDir"),
    ("bundlesDir", "_bundlesDir"),
    ("analysisRootDir", "_analysisRootDir"),
    ("memoryDir", "_memoryDir"),
    ("memoriesPath", "_memoriesPath"),
    ("memoryMdPath", "_memoryMdPath"),
    ("storiesMdPath", "_storiesMdPath"),
    ("twinDir", "_twinDir"),
    ("webDir", "_webDir"),
    ("portalBundleDir", "_portalBundleDir"),
    ("chatsMdPath", "_chatsMdPath"),
    ("format_lexical_rel", "_legacyLexicalRel"),
    ("data_dir", "dataDir"),
    ("docs_dir", "docsDir"),
    ("bin_dir", "binDir"),
    ("archive_gateway_path", "_archiveGateway"),
    ("local_cas_archive_dir", "_localCasDir"),
    ("cas_archive_root", "casRoot"),
    ("accounts_root_dir", "_accountsRoot"),
    ("account_dir", "accountDir"),
    ("discover_accounts", "accounts"),
    ("snapshot_dir", "_legacySnapshotDir"),
    ("discover_snapshots", "snapshots"),
    ("takeout_dir", "_legacyTakeoutDir"),
    ("gemini_apps_activity_dir", "_legacyGeminiDir"),
    ("ai_mode_activity_dir", "_legacyAiModeDir"),
    ("stream_cas_dir", "_legacyStreamCasDir"),
    ("intermediary_root_dir", "_interRootDir"),
    ("intermediary_stream_dir", "_legacyInterStreamDir"),
    ("chat_mirrors_dir", "chatMirrorsDir"),
    ("bundles_dir", "_bundlesDir"),
    ("analysis_root_dir", "_analysisRootDir"),
    ("chat_analysis_dir", "_legacyChatAnalysisDir"),
    ("memory_dir", "_memoryDir"),
    ("memories_jsonl_path", "_memoriesPath"),
    ("memory_md_path", "_memoryMdPath"),
    ("stories_index_md_path", "_storiesMdPath"),
    ("story_weaver_dir", "_twinDir"),
    ("web_dir", "_webDir"),
    ("portal_bundle_dir", "_portalBundleDir"),
    ("workspace_chats_md_path", "_chatsMdPath"),
    ("_validate_token", "_validateToken"),
    ("_lexical_path", "_lexicalPath"),
    ("_is_mount_available", "_isMountAvailable"),
):
    setattr(Paths, _alias, getattr(Paths, _target))
