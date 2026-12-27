"""Authoritative 60-service Google Takeout catalog and WMH priority tiers."""

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from mxy import qs  # Paths
from mxy.core import log  # TextTable


class TakeoutCatalog:
    """Encodes Google Takeout's 60 services, data-ids, folders, and tiers A..F."""

    TIER_LABELS: Dict[str, str] = {
        "A": "Metadata - Always Useful",
        "B": "Use Daily",
        "C": "Use Enough to Be Useful",
        "D": "Use Sparingly",
        "E": "Need to Start Using",
        "F": "Do Not Use",
    }
    ACTIVE_TIERS: Tuple[str, ...] = ("A", "B", "C")
    DISTINCT_DEVICE_STREAMS: Dict[str, str] = {
        "fitbit": (
            "Legacy Fitbit device archives remain distinct from Takeout "
            "Google Health (data-id=fitbit -> stream health)."
        ),
        "pixel_watch": (
            "Wear OS / Pixel Watch sensor exports map alongside Takeout "
            "Google Health (data-id=fitbit -> stream health)."
        ),
    }

    # (data_id, name, stream, tier, sprint_id, folder, alt_folders, summary)
    _RAW_SERVICES: Tuple[Tuple[str, str, str, str, str, str, Tuple[str, ...], str], ...] = (
        # Tier A: Metadata -- Always Useful (7)
        ("access_log_activity", "Access Log Activity", "access_log", "A", "QS-TKO-ACCESS", "Access Log Activity", (), "Account access and security activity logs."),
        ("android_device_config", "Android Device Configuration Service", "android_config", "A", "QS-TKO-ANDROID", "Android Device Configuration Service", (), "Android device attributes, versions, and identifiers."),
        ("android_studio", "Android Studio", "android_studio", "A", "QS-TKO-ASTUDIO", "Android Studio", (), "Usage data for Android Studio services and tools."),
        ("google_account", "Google Account", "gaccount", "A", "QS-TKO-ACCOUNT", "Google Account", (), "Account registration and activity records."),
        ("my_activity", "My Activity", "gactivity", "A", "QS-TKO-MYACT", "My Activity", ("My Activity/Gemini Apps",), "Cross-product activity logs including Gemini Apps."),
        ("pixel", "Pixel", "pixel", "A", "QS-TKO-PIXEL", "Pixel", (), "Usage and diagnostic data from Pixel devices."),
        ("location_history", "Timeline", "location", "A", "QS-TKO-TIMELINE", "Location History (Timeline)", ("Timeline", "Location History"), "Location Timeline settings, semantic visits, and routes."),
        # Tier B: Use Daily (15)
        ("chrome", "Chrome", "chrome", "B", "QS-TKO-CHROME", "Chrome", (), "Chrome bookmarks, history, extensions, and settings."),
        ("drive", "Drive", "drive", "B", "QS-TKO-DRIVE", "Drive", (), "Owned files stored in My Drive and Computers."),
        ("gemini", "Gemini", "gemini", "B", "QS-TKO-GEMINI", "Gemini", ("My Activity/Gemini Apps",), "Gemini Gems, Skills, and Scheduled Actions."),
        ("corto", "Gemini in Workspace", "gemini_workspace", "B", "QS-TKO-GEMWKSP", "Gemini in Workspace", (), "Content stored in Gemini in Workspace."),
        ("hangouts_chat", "Google Chat", "gchat", "B", "QS-GCHAT-TKO", "Google Chat", ("Google Chat/Groups", "Google Chat/Users"), "Google Chat users, groups, messages, and attachments."),
        ("fi", "Google Fi Wireless", "phone", "B", "QS-TKO-FI", "Google Fi Wireless", ("Google Fi",), "Google Fi phone number, call logs, and voicemails."),
        ("fitbit", "Google Health", "health", "B", "QS-TKO-HEALTH", "Google Health", ("Fitbit", "Fit"), "Google Health activity, exercise, sleep, and heart rate."),
        ("meet", "Google Meet", "meet", "B", "QS-TKO-MEET", "Google Meet", (), "Conference metadata stored in Google Meet."),
        ("photos", "Google Photos", "photos", "B", "QS-TKO-PHOTOS", "Google Photos", (), "Photos, videos, and JSON metadata from Google Photos."),
        ("groups", "Groups", "groups", "B", "QS-TKO-GROUPS", "Groups", (), "Usage data for Google Groups and owned groups."),
        ("keep", "Keep", "keep", "B", "QS-TKO-KEEP", "Keep", (), "Google Keep notes, checklists, and media attachments."),
        ("gmail", "Mail", "gmail", "B", "QS-GMAIL-TKO", "Mail", (), "Gmail messages and attachments in MBOX format."),
        ("maps", "Maps", "maps", "B", "QS-TKO-MAPS", "Maps", (), "Maps preferences, saved places, and contributions."),
        ("voice", "Voice", "phone", "B", "QS-TKO-VOICE", "Voice", (), "Google Voice calls, SMS/MMS, and voicemails."),
        ("youtube", "YouTube and YouTube Music", "youtube", "B", "QS-TKO-YOUTUBE", "YouTube and YouTube Music", ("YouTube",), "YouTube watch/search history, comments, and playlists."),
        # Tier C: Use Enough to Be Useful (4)
        ("contacts", "Contacts", "contacts", "C", "QS-TKO-CONTACTS", "Contacts", (), "Contacts and contact photos across Google products."),
        ("bond", "Google Finance", "finance", "C", "QS-TKO-FINANCE", "Google Finance", (), "Stock portfolios, watchlists, and Finance threads."),
        ("play_movies", "Google Play Movies & TV", "play_movies", "C", "QS-TKO-MOVIES", "Google Play Movies & TV", (), "Preferences, watchlist, and ratings."),
        ("saved", "Saved", "saved", "C", "QS-TKO-SAVED", "Saved", (), "Saved links, images, and places from Search and Maps."),
        # Tier D: Use Sparingly (5)
        ("alerts", "Alerts", "alerts", "D", "", "Alerts", (), "Google Alerts subscription metadata."),
        ("calendar", "Calendar", "calendar", "D", "", "Calendar", (), "Calendar events in iCalendar (.ics) format."),
        ("earth", "Google Earth", "earth", "D", "", "Google Earth", (), "Google Earth projects, folders, features, and media."),
        ("google_play", "Google Play Store", "play_store", "D", "", "Google Play Store", (), "Play Store app installs, ratings, and orders."),
        ("google_store", "Google Store", "google_store", "D", "", "Google Store", (), "Google Store purchases, subscriptions, and reviews."),
        # Tier E: Need to Start Using (12)
        ("flow", "Flow", "flow", "E", "", "Flow", (), "Images and videos created in Google Flow."),
        ("business_profile", "Google Business Profile", "business_profile", "E", "", "Google Business Profile", (), "Data related to Google Business Profiles."),
        ("developers", "Google Developers", "developers", "E", "", "Google Developers", (), "Developer Profile records and associated activity."),
        ("google_pay", "Google Pay", "gpay", "E", "", "Google Pay", (), "Payment activity from Google Pay."),
        ("google_wallet", "Google Wallet", "wallet", "E", "", "Google Wallet", (), "Tickets, passes, transit cards, and wallet receipts."),
        ("home_app", "Home App", "home_app", "E", "", "Home App", (), "Device, room, home, and history data from Home App."),
        ("my_maps", "My Maps", "my_maps", "E", "", "My Maps", (), "Custom maps, layers, features, and media."),
        ("nest", "Nest", "nest", "E", "", "Nest", (), "Nest device data and Nestcam video history."),
        ("news", "News", "news", "E", "", "News", (), "Google News magazines, categories, and sources."),
        ("notebooklm", "NotebookLM", "notebooklm", "E", "", "NotebookLM", (), "NotebookLM notebooks, sources, and generated content."),
        ("phone_audio", "Phone Audio", "phone_audio", "E", "", "Phone Audio", (), "Phone audio recordings and transcriptions."),
        ("tasks", "Tasks", "tasks", "E", "", "Tasks", (), "Open and completed Google Tasks items."),
        # Tier F: Do Not Use (17)
        ("arts_and_culture", "Arts & Culture", "arts_culture", "F", "", "Arts & Culture", (), "Favorites and galleries from Arts & Culture."),
        ("blogger", "Blogger", "blogger", "F", "", "Blogger", (), "Blogger blogs, posts, pages, comments, and media."),
        ("classroom", "Classroom", "classroom", "F", "", "Classroom", (), "Classroom courses, posts, submissions, and rosters."),
        ("discover", "Discover", "discover", "F", "", "Discover", (), "Follows, likes, and hidden settings in Discover."),
        ("cloud_search", "Google Cloud Search", "cloud_search", "F", "", "Google Cloud Search", (), "Cloud Search indexing metadata and search activity."),
        ("feedback", "Google Feedback", "feedback", "F", "", "Google Feedback", (), "Feedback reports submitted across Google products."),
        ("help_communities", "Google Help Communities", "help_communities", "F", "", "Google Help Communities", (), "Questions, replies, and images in Help Communities."),
        ("play_games", "Google Play Games Services", "play_games", "F", "", "Google Play Games Services", (), "Achievements, scores, and Play Games activity."),
        ("surveys", "Google Product Surveys", "surveys", "F", "", "Google Product Surveys", (), "Responses submitted to in-product surveys."),
        ("shopping", "Google Shopping", "shopping", "F", "", "Google Shopping", (), "Google Shopping product reviews."),
        ("workspace_marketplace", "Google Workspace Marketplace", "marketplace", "F", "", "Google Workspace Marketplace", (), "Published Workspace Marketplace app metadata."),
        ("profile", "Profile", "profile", "F", "", "Profile", (), "Google profile settings and images."),
        ("purchases", "Purchases & Reservations", "purchases", "F", "", "Purchases & Reservations", (), "Purchases and reservations across Search and Maps."),
        ("search_contributions", "Search Contributions", "search_contrib", "F", "", "Search Contributions", (), "Search ratings, reviews, comments, and edits."),
        ("search_notifications", "Search Notifications", "search_notif", "F", "", "Search Notifications", (), "Notification configurations and topic follows."),
        ("street_view", "Street View", "street_view", "F", "", "Street View", (), "Images and videos uploaded to Street View."),
        ("tenor", "Tenor", "tenor", "F", "", "Tenor", (), "Tenor profile, GIF packs, and uploads."),
    )

    _STREAM_ALIASES: Dict[str, Tuple[str, ...]] = {
        qs.Paths.STREAM_GEMINI: ("my_activity", "gemini"),
        qs.Paths.LEGACY_STREAM_GEMINI: ("my_activity", "gemini"),
        "health": ("fitbit",),
        "google_health": ("fitbit",),
        "fit": ("fitbit",),
        "pixel_watch": ("fitbit",),
        "timeline": ("location_history",),
        "mail": ("gmail",),
        "chat": ("hangouts_chat",),
        "google_chat": ("hangouts_chat",),
        "voice": ("voice",),
        "fi": ("fi",),
    }

    _CACHE: Optional[List[Dict[str, Any]]] = None

    @classmethod
    def _buildRow(cls, raw: Tuple[str, str, str, str, str, str, Tuple[str, ...], str]) -> Dict[str, Any]:
        """Convert one compact raw tuple into a canonical service dictionary."""
        data_id, name, stream, tier, sprint_id, folder, alts, summary = raw
        return {
            "data_id": data_id,
            "name": name,
            "stream": stream,
            "tier": tier,
            "tier_label": cls.TIER_LABELS[tier],
            "sprint_id": sprint_id,
            "folder": folder,
            "alt_folders": list(alts),
            "summary": summary,
        }

    @classmethod
    def allServices(cls) -> List[Dict[str, Any]]:
        """Return copies of all 60 canonical Google Takeout service records."""
        if cls._CACHE is None:
            cls._CACHE = [cls._buildRow(r) for r in cls._RAW_SERVICES]
        return [dict(item) for item in cls._CACHE]

    @classmethod
    def byDataId(cls, data_id: str) -> Optional[Dict[str, Any]]:
        """Lookup one Takeout service by exact case-insensitive data-id."""
        key = str(data_id or "").strip().lower()
        for svc in cls.allServices():
            if svc["data_id"] == key:
                return svc
        return None

    @classmethod
    def byFolder(cls, folder: str) -> Optional[Dict[str, Any]]:
        """Match a Takeout/<Service> folder name (including alt_folders)."""
        key = str(folder or "").strip().strip("/").lower()
        if not key:
            return None
        for svc in cls.allServices():
            cands = [svc["folder"].lower(), svc["name"].lower()]
            cands.extend(a.lower() for a in svc["alt_folders"])
            if key in cands:
                return svc
        return None

    @classmethod
    def byStream(cls, stream: str) -> List[Dict[str, Any]]:
        """Return all Takeout services mapped to a canonical QS stream slug."""
        key = str(stream or "").strip().lower()
        if key in cls._STREAM_ALIASES:
            hits = [cls.byDataId(did) for did in cls._STREAM_ALIASES[key]]
            return [h for h in hits if h is not None]
        return [s for s in cls.allServices() if s["stream"] == key]

    @classmethod
    def byTier(cls, tier: str) -> List[Dict[str, Any]]:
        """Return all Takeout services belonging to priority tier A..F."""
        key = str(tier or "").strip().upper()
        if key not in cls.TIER_LABELS:
            raise ValueError(
                f"Unknown Takeout tier {tier!r}; expected A..F."
            )
        return [s for s in cls.allServices() if s["tier"] == key]

    @classmethod
    def activeServices(cls) -> List[Dict[str, Any]]:
        """Return all 26 active sprint services across priority tiers A, B, C."""
        return [s for s in cls.allServices() if s["tier"] in cls.ACTIVE_TIERS]

    @classmethod
    def resolve(cls, token: str) -> List[Dict[str, Any]]:
        """Resolve a data-id, stream slug, alias, folder, or service name."""
        raw = str(token or "").strip()
        low = raw.lower()
        if not low:
            return []
        if low in cls._STREAM_ALIASES:
            hits = [cls.byDataId(d) for d in cls._STREAM_ALIASES[low]]
            return [h for h in hits if h is not None]
        exact_id = cls.byDataId(low)
        if exact_id is not None:
            return [exact_id]
        by_st = [s for s in cls.allServices() if s["stream"] == low]
        if by_st:
            return by_st
        by_f = cls.byFolder(raw)
        if by_f is not None:
            return [by_f]
        return []

    @classmethod
    def tierSummary(cls) -> List[Dict[str, Any]]:
        """Return per-tier service counts across priority tiers A..F."""
        counts: Dict[str, int] = {t: 0 for t in cls.TIER_LABELS}
        for svc in cls.allServices():
            counts[svc["tier"]] += 1
        return [
            {"tier": t, "label": lbl, "count": counts[t]}
            for t, lbl in cls.TIER_LABELS.items()
        ]

    @classmethod
    def formatTable(
        cls,
        services: Optional[Sequence[Mapping[str, Any]]] = None,
        max_width: int = 80,
        title: str = "[GOOGLE TAKEOUT CATALOG]",
    ) -> str:
        """Render <=80-column TextTable listing services, data-ids, and tiers."""
        rows = list(services) if services is not None else cls.allServices()
        tbl = log.TextTable(
            [
                {"key": "tier", "label": "T", "width": 2, "align": "left"},
                {"key": "stream", "label": "STREAM", "width": 16, "align": "left"},
                {"key": "data_id", "label": "DATA_ID", "width": 21, "align": "left"},
                {"key": "name", "label": "TAKEOUT SERVICE", "width": max(16, max_width - 47), "align": "left"},
            ],
            title=f"{title} ({len(rows)} services)",
            max_width=max_width,
        )
        return tbl.render(rows)
