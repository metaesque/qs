"""Four-tier Gmail significance classifier and sub-email discourse pairer."""

import email.utils
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from .QuoteStripper import QuoteStripper


class EmailClassifier:
    """Classifies emails into S/A/B/C tiers and builds sub-email exchange pairs."""

    TIER_S = "S"
    TIER_A = "A"
    TIER_B = "B"
    TIER_C = "C"
    TIER_META: Dict[str, Tuple[str, int]] = {
        TIER_S: ("authored_human", 100),
        TIER_A: ("direct_human_inbound", 80),
        TIER_B: ("transactional_record", 50),
        TIER_C: ("bulk_or_automated", 20),
    }
    DEFAULT_OWNER_EMAILS: Tuple[str, ...] = ("operator@example.com",)
    SENT_LABELS = frozenset({
        "sent",
        "sent mail",
        "[gmail]/sent mail",
    })
    BULK_PRECEDENCE = frozenset({
        "bulk",
        "list",
        "junk",
        "auto_reply",
    })
    _NOREPLY_LOCAL_RE = re.compile(
        r"^(?:no[-_.]?reply|do[-_.]?not[-_.]?reply|notifications?|alerts?|"
        r"billing|receipts?|orders?|shipping|invoices?|statements?|"
        r"security|mailer-daemon|postmaster|support|payments?)(?:[+.].*)?$",
        re.IGNORECASE,
    )
    _TRANSACTIONAL_SUBJ_RE = re.compile(
        r"\b(?:"
        r"receipt|invoice|order\s*(?:#\d+|confirmation|confirmed|shipped|"
        r"delivered|update)|payment\s+(?:received|confirmation|processed|"
        r"failed|due)|shipping\s+(?:confirmation|update|notice)|"
        r"tracking\s+(?:number|update)|billing\s+statement|"
        r"monthly\s+statement|bank\s+statement|security\s+alert|"
        r"sign-?in\s+alert|verification\s+code|one-time\s+(?:code|passcode)|"
        r"password\s+reset|booking\s+confirmation|reservation\s+confirmed|"
        r"flight\s+itinerary|e-ticket|tax\s+(?:receipt|document|statement)|"
        r"account\s+alert|wire\s+transfer|e-?transfer"
        r")\b",
        re.IGNORECASE,
    )

    @classmethod
    def extractAddrs(cls, raw_header: Any) -> List[str]:
        """Extract deduplicated lowercase email addresses from a header string."""
        text = str(raw_header or "").strip()
        if not text:
            return []
        addrs: List[str] = []
        seen: Set[str] = set()
        for _name, addr in email.utils.getaddresses([text]):
            cleaned = str(addr or "").strip().lower()
            if cleaned and "@" in cleaned and cleaned not in seen:
                seen.add(cleaned)
                addrs.append(cleaned)
        return addrs

    @classmethod
    def normOwnerEmails(
        cls,
        owner_emails: Optional[Iterable[str]] = None,
        account: str = "",
    ) -> Set[str]:
        """Resolve normalized lowercase owner email set from args and account."""
        out: Set[str] = set()
        if owner_emails is not None:
            for item in owner_emails:
                extracted = cls.extractAddrs(item)
                if extracted:
                    out.update(extracted)
                    continue
                raw = str(item or "").strip().lower()
                if raw and "@" in raw and "<" not in raw and ">" not in raw:
                    out.add(raw)
        acct_addrs = cls.extractAddrs(account)
        if acct_addrs:
            out.update(acct_addrs)
        else:
            acct = str(account or "").strip().lower()
            if acct and "@" in acct and "<" not in acct and ">" not in acct:
                out.add(acct)
        if not out:
            out.update(cls.DEFAULT_OWNER_EMAILS)
        return out

    @staticmethod
    def _normHeaders(headers: Optional[Mapping[str, Any]]) -> Dict[str, str]:
        """Lowercase header map keys and stringify trimmed values."""
        if not isinstance(headers, Mapping):
            return {}
        return {
            str(k).strip().lower(): str(v or "").strip()
            for k, v in headers.items()
            if str(k).strip()
        }

    @classmethod
    def isBulk(
        cls, headers: Optional[Mapping[str, Any]]
    ) -> Tuple[bool, List[str]]:
        """Detect bulk/automated mail via List-Id, Unsubscribe, Precedence, etc."""
        hdrs = cls._normHeaders(headers)
        reasons: List[str] = []
        if hdrs.get("list-id"):
            reasons.append("list-id")
        if hdrs.get("list-unsubscribe"):
            reasons.append("list-unsubscribe")
        prec = hdrs.get("precedence", "").lower()
        if prec in cls.BULK_PRECEDENCE:
            reasons.append(f"precedence:{prec}")
        auto_sub = hdrs.get("auto-submitted", "").lower()
        if auto_sub and auto_sub != "no":
            reasons.append(f"auto-submitted:{auto_sub}")
        if hdrs.get("feedback-id"):
            reasons.append("feedback-id")
        return bool(reasons), reasons

    @classmethod
    def isTransactional(
        cls,
        from_header: str,
        subject: str,
        headers: Optional[Mapping[str, Any]] = None,
    ) -> Tuple[bool, List[str]]:
        """Detect transactional receipts, invoices, orders, alerts, or noreply."""
        reasons: List[str] = []
        for addr in cls.extractAddrs(from_header):
            local = addr.split("@", 1)[0]
            if cls._NOREPLY_LOCAL_RE.match(local):
                reasons.append(f"sender:{local}")
                break
        subj = str(subject or "").strip()
        if subj and cls._TRANSACTIONAL_SUBJ_RE.search(subj):
            reasons.append("subject:transactional")
        _ = headers
        return bool(reasons), reasons

    @classmethod
    def classify(
        cls,
        message: Mapping[str, Any],
        owner_emails: Optional[Iterable[str]] = None,
        account: str = "",
    ) -> Dict[str, Any]:
        """Classify one parsed Gmail message into Tier S, A, B, or C."""
        owners = cls.normOwnerEmails(owner_emails=owner_emails, account=account)
        hdrs = cls._normHeaders(message.get("headers"))
        from_hdr = str(message.get("from_header") or hdrs.get("from") or "")
        to_hdr = str(message.get("to_header") or hdrs.get("to") or "")
        cc_hdr = str(message.get("cc_header") or hdrs.get("cc") or "")
        subj = str(message.get("subject") or hdrs.get("subject") or "")

        from_addrs = cls.extractAddrs(from_hdr)
        sender = from_addrs[0] if from_addrs else ""
        recips = cls.extractAddrs(f"{to_hdr}, {cc_hdr}")
        labels = [
            str(lbl or "").strip().lower()
            for lbl in (message.get("gm_labels") or ())
        ]

        owner_match = any(a in owners for a in from_addrs)
        sent_match = any(lbl in cls.SENT_LABELS for lbl in labels)
        auto_sub = hdrs.get("auto-submitted", "").lower()
        is_auto = bool(auto_sub and auto_sub != "no")

        if (owner_match or sent_match) and not is_auto:
            reasons = []
            if owner_match:
                reasons.append("owner_email")
            if sent_match:
                reasons.append("sent_label")
            tier = cls.TIER_S
        else:
            bulk_hit, bulk_reasons = cls.isBulk(hdrs)
            if bulk_hit:
                tier = cls.TIER_C
                reasons = bulk_reasons
            else:
                tx_hit, tx_reasons = cls.isTransactional(from_hdr, subj, hdrs)
                if tx_hit:
                    tier = cls.TIER_B
                    reasons = tx_reasons
                else:
                    tier = cls.TIER_A
                    reasons = ["direct_inbound"]

        label, score = cls.TIER_META[tier]
        return {
            "tier": tier,
            "tier_label": label,
            "significance": score,
            "is_owner": tier == cls.TIER_S,
            "reasons": reasons,
            "sender_email": sender,
            "recipient_emails": recips,
        }

    @staticmethod
    def _normMsgId(raw_id: Any) -> str:
        """Normalize an RFC 822 Message-ID token for exact map lookups."""
        return str(raw_id or "").strip().lower()

    @staticmethod
    def _parentFreshText(parent: Optional[Mapping[str, Any]]) -> str:
        """Extract clean unquoted fresh body text from a parent message dict."""
        if not isinstance(parent, Mapping):
            return ""
        if parent.get("fresh_body"):
            return str(parent["fresh_body"]).strip()
        raw = str(
            parent.get("stripped_body")
            or parent.get("text_body")
            or ""
        )
        if not raw.strip():
            return ""
        return QuoteStripper.splitDiscourse(raw)["fresh_body"]

    @classmethod
    def buildExchanges(
        cls,
        message: Mapping[str, Any],
        parent_map: Optional[Mapping[str, Mapping[str, Any]]] = None,
        prev_msg: Optional[Mapping[str, Any]] = None,
        owner_emails: Optional[Iterable[str]] = None,
        account: str = "",
    ) -> List[Dict[str, Any]]:
        """Build sub-email inline-quote or parent-reply exchange_units."""
        cls_info = (
            {
                "tier": str(message["tier"]),
                "is_owner": bool(message.get("is_owner")),
                "sender_email": str(message.get("sender_email") or ""),
            }
            if "tier" in message and "is_owner" in message
            else cls.classify(message, owner_emails=owner_emails, account=account)
        )
        if cls_info["tier"] == cls.TIER_C:
            return []

        raw_body = str(
            message.get("text_body") or message.get("stripped_body") or ""
        )
        if "inline_pairs" in message and "fresh_body" in message:
            inline_pairs = list(message.get("inline_pairs") or ())
            fresh_body = str(message.get("fresh_body") or "").strip()
        else:
            disc = QuoteStripper.splitDiscourse(raw_body)
            inline_pairs = disc["inline_pairs"]
            fresh_body = disc["fresh_body"]

        msg_id = str(message.get("message_id") or "").strip()
        thread_id = str(
            message.get("gm_thrid") or message.get("thread_id") or ""
        ).strip()
        in_reply = str(message.get("in_reply_to") or "").strip()

        parent: Optional[Mapping[str, Any]] = None
        link_source = ""
        if in_reply and parent_map:
            parent = parent_map.get(cls._normMsgId(in_reply))
            if parent is not None:
                link_source = "in_reply_to"
        if parent is None and prev_msg is not None:
            prev_id = cls._normMsgId(prev_msg.get("message_id"))
            if not prev_id or prev_id != cls._normMsgId(msg_id):
                parent = prev_msg
                link_source = "gm_thrid"

        parent_id = str(parent.get("message_id") or in_reply).strip() if parent else in_reply
        stim_actor = (
            str(parent.get("sender_email") or parent.get("from_header") or "")
            if parent
            else ""
        )
        resp_actor = cls_info["sender_email"] or str(
            message.get("from_header") or ""
        )

        if inline_pairs:
            return [
                {
                    "kind": "inline_quote_reply",
                    "index": idx,
                    "thread_id": thread_id,
                    "message_id": msg_id,
                    "parent_message_id": parent_id,
                    "link_source": link_source or "inline_quote",
                    "stimulus_actor": stim_actor,
                    "response_actor": resp_actor,
                    "response_is_owner": bool(cls_info["is_owner"]),
                    "stimulus_text": str(pair["quote_text"]),
                    "response_text": str(pair["reply_text"]),
                }
                for idx, pair in enumerate(inline_pairs)
            ]

        parent_fresh = cls._parentFreshText(parent)
        if parent is not None and parent_fresh and fresh_body:
            return [
                {
                    "kind": "parent_reply",
                    "index": 0,
                    "thread_id": thread_id,
                    "message_id": msg_id,
                    "parent_message_id": parent_id,
                    "link_source": link_source,
                    "stimulus_actor": stim_actor,
                    "response_actor": resp_actor,
                    "response_is_owner": bool(cls_info["is_owner"]),
                    "stimulus_text": parent_fresh,
                    "response_text": fresh_body,
                }
            ]
        return []

    @classmethod
    def enrichThread(
        cls,
        messages: Sequence[Mapping[str, Any]],
        owner_emails: Optional[Iterable[str]] = None,
        account: str = "",
    ) -> List[Dict[str, Any]]:
        """Sort a thread chronologically, classify each email, and pair replies."""
        ordered = sorted(
            messages,
            key=lambda m: (
                int(m.get("timestamp_epoch_ms") or 0),
                str(m.get("message_id") or ""),
            ),
        )
        parent_map: Dict[str, Dict[str, Any]] = {}
        enriched: List[Dict[str, Any]] = []

        for raw_msg in ordered:
            item = dict(raw_msg)
            body_src = str(
                item.get("text_body") or item.get("stripped_body") or ""
            )
            disc = QuoteStripper.splitDiscourse(body_src)
            tier_info = cls.classify(
                item, owner_emails=owner_emails, account=account
            )
            item.update({
                "tier": tier_info["tier"],
                "tier_label": tier_info["tier_label"],
                "significance": tier_info["significance"],
                "is_owner": tier_info["is_owner"],
                "tier_reasons": tier_info["reasons"],
                "sender_email": tier_info["sender_email"],
                "recipient_emails": tier_info["recipient_emails"],
                "stripped_body": disc["stripped_body"],
                "fresh_body": disc["fresh_body"],
                "footer_stripped_bytes": disc["footer_stripped_bytes"],
                "had_footer": disc["had_footer"],
                "has_inline_quotes": disc["has_inline_quotes"],
                "inline_pairs": disc["inline_pairs"],
            })
            prev_msg = enriched[-1] if enriched else None
            item["exchange_units"] = cls.buildExchanges(
                item,
                parent_map=parent_map,
                prev_msg=prev_msg,
                owner_emails=owner_emails,
                account=account,
            )
            mid_key = cls._normMsgId(item.get("message_id"))
            if mid_key:
                parent_map[mid_key] = item
            enriched.append(item)
        return enriched

    @classmethod
    def summarizeTiers(
        cls, messages: Sequence[Mapping[str, Any]]
    ) -> Dict[str, Any]:
        """Aggregate 4-tier counts and sub-email exchange_unit totals."""
        counts: Dict[str, int] = {
            cls.TIER_S: 0,
            cls.TIER_A: 0,
            cls.TIER_B: 0,
            cls.TIER_C: 0,
        }
        inline_units = 0
        parent_units = 0
        for msg in messages:
            tier = str(msg.get("tier") or "").upper()
            if tier in counts:
                counts[tier] += 1
            for unit in msg.get("exchange_units") or ():
                if unit.get("kind") == "inline_quote_reply":
                    inline_units += 1
                elif unit.get("kind") == "parent_reply":
                    parent_units += 1
        return {
            "total_messages": len(messages),
            "tier_counts": counts,
            "exchange_units_total": inline_units + parent_units,
            "inline_exchange_units": inline_units,
            "parent_exchange_units": parent_units,
        }
