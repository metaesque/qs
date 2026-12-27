"""Native Space topic_id and 90-minute inactivity-gap DM thread stitcher."""

import hashlib
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from .ChatStreamer import ChatStreamer


class ThreadStitcher:
    """Stitches Google Chat messages into native-topic or gap-heuristic threads."""

    DEFAULT_GAP_MINUTES = 90.0
    MODE_NATIVE = "native_topic"
    MODE_GAP = "gap_heuristic"

    TIER_S = "S"
    TIER_A = "A"
    TIER_C = "C"

    @classmethod
    def normOwnerEmails(
        cls,
        owner_emails: Optional[Iterable[str]] = None,
        account: str = "",
    ) -> Set[str]:
        """Normalize owner email addresses and optional account email into a set."""
        out: Set[str] = set()
        for raw in owner_emails or ():
            val = str(raw or "").strip().lower()
            if val:
                out.add(val)
        acct = str(account or "").strip().lower()
        if acct and "@" in acct:
            out.add(acct)
        return out

    @classmethod
    def scoreMessage(
        cls,
        msg: Mapping[str, Any],
        owner_emails: Optional[Iterable[str]] = None,
        account: str = "",
    ) -> Dict[str, Any]:
        """Classify one Google Chat message into S/A/C tier and significance."""
        owners = cls.normOwnerEmails(owner_emails=owner_emails, account=account)
        sender = str(msg.get("sender_email") or "").strip().lower()
        stype = str(msg.get("sender_type") or "Human").strip().lower()
        if bool(msg.get("is_deleted")):
            return {
                "tier": cls.TIER_C,
                "tier_label": "deleted_message",
                "significance": 20,
            }
        if sender and sender in owners:
            return {
                "tier": cls.TIER_S,
                "tier_label": "authored_human",
                "significance": 100,
            }
        if stype == "bot":
            return {
                "tier": cls.TIER_C,
                "tier_label": "bot_or_automated",
                "significance": 30,
            }
        return {
            "tier": cls.TIER_A,
            "tier_label": "direct_human_inbound",
            "significance": 80,
        }

    @classmethod
    def nativeThreadId(cls, group_slug: str, topic_id: str) -> str:
        """Build deterministic thread_id for a native Space topic_id."""
        slug = ChatStreamer.groupSlug(group_slug)
        seed = f"{slug}|topic|{str(topic_id).strip()}"
        digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
        return f"gct_{digest}"

    @classmethod
    def gapThreadId(cls, group_slug: str, first_msg: Mapping[str, Any]) -> str:
        """Build deterministic thread_id anchored on first message of a DM burst."""
        slug = ChatStreamer.groupSlug(group_slug)
        ts = int(first_msg.get("timestamp_epoch_ms") or 0)
        lid = str(
            first_msg.get("logical_id")
            or first_msg.get("message_id")
            or first_msg.get("content_sha256")
            or ""
        ).strip()
        seed = f"{slug}|gap|{ts}|{lid}"
        digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
        return f"gcd_{digest}"

    @staticmethod
    def _sortKey(msg: Mapping[str, Any]) -> Tuple[int, str, str]:
        """Sort messages chronologically with deterministic logical_id tie-break."""
        return (
            int(msg.get("timestamp_epoch_ms") or 0),
            str(msg.get("logical_id") or ""),
            str(msg.get("content_sha256") or ""),
        )

    @classmethod
    def _buildThread(
        cls,
        thread_id: str,
        stitch_mode: str,
        topic_id: str,
        gap_minutes: float,
        g_info: Mapping[str, Any],
        msgs: Sequence[Mapping[str, Any]],
        owner_emails: Optional[Iterable[str]],
        account: str,
    ) -> Dict[str, Any]:
        """Assemble one enriched conversational thread dictionary."""
        ordered = sorted(msgs, key=cls._sortKey)
        enriched: List[Dict[str, Any]] = []
        participants: Set[str] = set()
        dates: List[str] = []
        tier_counts: Dict[str, int] = {cls.TIER_S: 0, cls.TIER_A: 0, cls.TIER_C: 0}

        for raw_m in ordered:
            score = cls.scoreMessage(
                raw_m, owner_emails=owner_emails, account=account
            )
            row = dict(raw_m)
            row["thread_id"] = thread_id
            row["stitch_mode"] = stitch_mode
            row["tier"] = score["tier"]
            row["tier_label"] = score["tier_label"]
            row["significance"] = score["significance"]
            enriched.append(row)
            tier_counts[score["tier"]] = tier_counts.get(score["tier"], 0) + 1
            actor = str(
                row.get("sender_email") or row.get("sender_name") or ""
            ).strip()
            if actor:
                participants.add(actor)
            ymd = str(row.get("date_ymd") or "").strip()
            if ymd:
                dates.append(ymd)

        first_ms = int(enriched[0].get("timestamp_epoch_ms") or 0) if enriched else 0
        last_ms = int(enriched[-1].get("timestamp_epoch_ms") or 0) if enriched else 0
        return {
            "schema_version": 1,
            "thread_id": thread_id,
            "stitch_mode": stitch_mode,
            "topic_id": topic_id,
            "gap_minutes": float(gap_minutes),
            "group_id": str(g_info.get("group_id") or ""),
            "group_slug": str(g_info.get("group_slug") or ""),
            "group_name": str(g_info.get("name") or ""),
            "group_kind": str(g_info.get("group_kind") or "dm"),
            "first_epoch_ms": first_ms,
            "last_epoch_ms": last_ms,
            "first_date_ymd": min(dates) if dates else "",
            "last_date_ymd": max(dates) if dates else "",
            "message_count": len(enriched),
            "participants": sorted(participants),
            "tier_counts": tier_counts,
            "messages": enriched,
        }

    @classmethod
    def _splitByGap(
        cls, ordered_flat: Sequence[Mapping[str, Any]], gap_ms: int
    ) -> List[List[Mapping[str, Any]]]:
        """Split chronological flat messages whenever inactivity exceeds gap_ms."""
        if not ordered_flat:
            return []
        clusters: List[List[Mapping[str, Any]]] = [[ordered_flat[0]]]
        prev_ts = int(ordered_flat[0].get("timestamp_epoch_ms") or 0)
        for msg in ordered_flat[1:]:
            cur_ts = int(msg.get("timestamp_epoch_ms") or 0)
            if prev_ts > 0 and cur_ts > 0 and (cur_ts - prev_ts) > gap_ms:
                clusters.append([msg])
            else:
                clusters[-1].append(msg)
            if cur_ts > 0:
                prev_ts = cur_ts
        return clusters

    @classmethod
    def stitchGroup(
        cls,
        messages: Sequence[Mapping[str, Any]],
        group_info: Optional[Mapping[str, Any]] = None,
        gap_minutes: float = DEFAULT_GAP_MINUTES,
        owner_emails: Optional[Iterable[str]] = None,
        account: str = "",
    ) -> List[Dict[str, Any]]:
        """Stitch one group's messages by native topic_id or inactivity gap."""
        if not messages:
            return []
        gap_min = max(0.0, float(gap_minutes))
        gap_ms = int(round(gap_min * 60_000.0))
        first = messages[0]
        g_info = dict(group_info or {})
        group_id = str(g_info.get("group_id") or first.get("group_id") or "unknown")
        slug = str(g_info.get("group_slug") or ChatStreamer.groupSlug(group_id))
        g_info.setdefault("group_id", group_id)
        g_info.setdefault("group_slug", slug)
        g_info.setdefault("name", str(first.get("group_name") or ""))
        g_info.setdefault("group_kind", str(first.get("group_kind") or "dm"))

        by_topic: Dict[str, List[Mapping[str, Any]]] = {}
        flat: List[Mapping[str, Any]] = []
        for msg in messages:
            tid = str(msg.get("topic_id") or "").strip()
            if tid:
                by_topic.setdefault(tid, []).append(msg)
            else:
                flat.append(msg)

        threads: List[Dict[str, Any]] = []
        for topic_id, t_msgs in sorted(by_topic.items()):
            th_id = cls.nativeThreadId(slug, topic_id)
            threads.append(
                cls._buildThread(
                    th_id,
                    cls.MODE_NATIVE,
                    topic_id,
                    gap_min,
                    g_info,
                    t_msgs,
                    owner_emails,
                    account,
                )
            )

        ordered_flat = sorted(flat, key=cls._sortKey)
        for cluster in cls._splitByGap(ordered_flat, gap_ms):
            th_id = cls.gapThreadId(slug, cluster[0])
            threads.append(
                cls._buildThread(
                    th_id,
                    cls.MODE_GAP,
                    "",
                    gap_min,
                    g_info,
                    cluster,
                    owner_emails,
                    account,
                )
            )

        threads.sort(
            key=lambda t: (int(t.get("first_epoch_ms") or 0), str(t["thread_id"]))
        )
        return threads

    @classmethod
    def summarizeThreads(
        cls, threads: Sequence[Mapping[str, Any]]
    ) -> Dict[str, Any]:
        """Aggregate thread counts, stitch modes, message totals, and tiers."""
        native_cnt = 0
        gap_cnt = 0
        msg_cnt = 0
        tiers: Dict[str, int] = {cls.TIER_S: 0, cls.TIER_A: 0, cls.TIER_C: 0}
        for th in threads:
            mode = str(th.get("stitch_mode") or "")
            if mode == cls.MODE_NATIVE:
                native_cnt += 1
            else:
                gap_cnt += 1
            msg_cnt += int(th.get("message_count") or 0)
            tc = th.get("tier_counts") or {}
            for key in tiers:
                tiers[key] += int(tc.get(key, 0))
        return {
            "thread_count": len(threads),
            "native_topic_threads": native_cnt,
            "gap_heuristic_threads": gap_cnt,
            "message_count": msg_cnt,
            "tier_counts": tiers,
        }
