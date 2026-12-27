"""Deterministic 5-archetype pre-filter for archived Gemini chats."""

import re
from typing import Any, Dict, List, Sequence

from mxy.qs.takeout.gemini import model  # Chat, Turn


class ArchetypeClassifier:
    """Classifies chats into rd, sprint, worker, dud, or other archetypes."""

    ARCHETYPE_RD = "rd"
    ARCHETYPE_SPRINT = "sprint"
    ARCHETYPE_WORKER = "worker"
    ARCHETYPE_DUD = "dud"
    ARCHETYPE_OTHER = "other"
    VALID_ARCHETYPES = (
        ARCHETYPE_RD,
        ARCHETYPE_SPRINT,
        ARCHETYPE_WORKER,
        ARCHETYPE_DUD,
        ARCHETYPE_OTHER,
    )

    WORKER_MARKER_RE = re.compile(
        r"(?:MISSION:\s*COMPLETE\s+VERBATIM\s+TRANSCRIPTION\s+OF\s+PART"
        + "|"
        + "<"
        + r"!--\s*AUDIOX_(?:PACK_HEAD|T1_HEAD_PAD|ACTIONS_SPLIT)"
        + r"|\[Canary:\s*(?:PART_\d+_INTACT|SYNTHESIS_INTACT|BATCH_SYNTHESIS_INTACT|ROLLUP_SYNTHESIS_INTACT)\]"
        + r"|MULTI-(?:TRANSCRIPT|SUMMARY)\s+BATCH\s+PACK"
        + r"|COMPACTORX_STAGE|Verbatim\s+Chunk\s+Compaction\s+Worker"
        + r"|compaction_prompts\.json\s+Stage\s+C[1-5])",
        re.IGNORECASE,
    )
    SPRINT_PROMPT_RE = re.compile(
        r"(?:^\s*###\s*AUTO-SPRINT\s+BATCH\b"
        r"|Stage-0\s+Discovery\s+Seed\s+for\s+Sprint\b"
        r"|SPRINT\s+AUTOMATED\s+1-ROUND\s+TRACEBACK\s+REPAIR\b"
        r"|\"start_sprint_discovery\"\s*:\s*true)",
        re.IGNORECASE | re.MULTILINE,
    )
    REFUSAL_OR_ABORT_RE = re.compile(
        r"^\s*(?:COMPACTED\b|HARD[\s_-]+STOP\b|\[HARD_STOP:|An\s+error\s+occurred\b)",
        re.IGNORECASE,
    )
    HCIP_DOMAIN_RE = re.compile(
        r"\b(?:hcip|hcip_sim|hays\s+community\s+innovation\s+park|hays\s+ag-energy"
        r"|southern\s+alberta\s+compute|holst\s+ventures|metaxy\s+research"
        r"|vera\s+rubin|nvl72|dsx\s+pod|800\s*vdc|se[\s-]30[\s-]13[\s-]14"
        r"|md\s+of\s+taber|brid\b|hsga\b|bow\s+river\s+gas|feeder\s+421s"
        r"|harnois|venlo|simson-maxwell|stringam|roland\s+labuhn|r8dius)\b",
        re.IGNORECASE,
    )
    WORKSPACE_RD_RE = re.compile(
        r"(?:\b(?:metaclaw|gemx|audiox|compactorx|hodo|hodo-serve|qs_takeout|hays75)\b"
        r"|AGENTS\.md|SPRINTS_BACKLOG\.md|WORKSPACE_INTERFACE\.md|WORKSPACE_INVENTORY\.md"
        r"|mxy\.(?:common|qs|audiox|hcip|todo|hodo|rfq))",
        re.IGNORECASE,
    )
    WORKSPACE_PATH_PREFIX_RE = re.compile(
        r"^(?:common|todo|hodo|gemx|audiox|compactorx|qs|hcip|hcip_sim|rfq|hays75|metamedia|config)/"
    )

    @classmethod
    def _isDudChat(cls, chat: Any) -> bool:
        """Return True if chat has zero usable turns or only trivial stubs."""
        if not chat.turns:
            return True
        usable_turns = 0
        total_prompt_chars = 0
        total_resp_chars = 0
        has_emitted_files = False

        for turn in chat.turns:
            p_clean = model.Turn.strip_protocol_stamps(turn.prompt.markdown)
            r_clean = model.Turn.strip_protocol_stamps(turn.response.markdown)
            total_prompt_chars += len(p_clean)
            total_resp_chars += len(r_clean)
            if turn.response.emitted_files:
                has_emitted_files = True
            if r_clean and not cls.REFUSAL_OR_ABORT_RE.match(r_clean):
                usable_turns += 1

        if usable_turns == 0:
            return True
        if (
            len(chat.turns) == 1
            and not has_emitted_files
            and total_prompt_chars < 32
            and total_resp_chars < 120
        ):
            return True
        return False

    @classmethod
    def _isWorkerChat(cls, chat: Any) -> bool:
        """Return True if chat is an AudioX or CompactorX mechanical worker."""
        for turn in chat.turns[ : 4]:
            if cls.WORKER_MARKER_RE.search(turn.prompt.markdown):
                return True
            if cls.WORKER_MARKER_RE.search(turn.response.markdown):
                return True
            for att_name in turn.prompt.attachmentNames():
                low = att_name.lower()
                if low.startswith(
                    ("transcripts_pack_", "summaries_pack_", "part01_of_")
                ):
                    return True
        return False

    @classmethod
    def _isSprintChat(cls, chat: Any) -> bool:
        """Return True if chat is a sprint planner or batch execution chat."""
        if chat.sprint_id:
            return True
        for turn in chat.turns:
            if turn.sprint_id:
                return True
            channels = {c.upper() for c in turn.response.capture_channels}
            if "SPRINT" in channels or "SPRINT_UPDATE" in channels:
                return True
            if cls.SPRINT_PROMPT_RE.search(turn.prompt.markdown):
                return True
        return False

    @classmethod
    def _inspectSignals(cls, chat: Any) -> Dict[str, bool]:
        """Detect HCIP domain keywords and MetaClaw workspace R&D signals."""
        is_hcip = bool(cls.HCIP_DOMAIN_RE.search(chat.title()))
        is_ws = bool(cls.WORKSPACE_RD_RE.search(chat.title()))

        for turn in chat.turns:
            if not is_hcip and (
                cls.HCIP_DOMAIN_RE.search(turn.prompt.markdown)
                or cls.HCIP_DOMAIN_RE.search(turn.response.markdown)
            ):
                is_hcip = True
            if not is_ws and (
                cls.WORKSPACE_RD_RE.search(turn.prompt.markdown)
                or cls.WORKSPACE_RD_RE.search(turn.response.markdown)
            ):
                is_ws = True
            for f_rel in turn.response.emitted_files:
                if f_rel.startswith(("hcip/", "hcip_sim/")):
                    is_hcip = True
                if cls.WORKSPACE_PATH_PREFIX_RE.match(f_rel):
                    is_ws = True
            for att in turn.all_attachments():
                low_name = (att.logical_name or att.display_name or "").lower()
                if low_name.startswith("hcip"):
                    is_hcip = True
                if (
                    low_name
                    in (
                        "agents.md",
                        "sprints_backlog.md",
                        "workspace_interface.md",
                    )
                    or low_name.endswith("_bundle.txt")
                ):
                    is_ws = True
            if is_hcip and is_ws:
                break
        return {"is_hcip": is_hcip, "is_workspace": is_ws}

    @classmethod
    def classifyChat(cls, chat: Any) -> Dict[str, Any]:
        """Return structured archetype classification and routing flags."""
        signals = cls._inspectSignals(chat)
        if cls._isDudChat(chat):
            archetype, reason = cls.ARCHETYPE_DUD, "empty_or_aborted"
        elif cls._isWorkerChat(chat):
            archetype = cls.ARCHETYPE_WORKER
            reason = "mechanical_audiox_or_compactorx_worker"
        elif cls._isSprintChat(chat):
            archetype, reason = cls.ARCHETYPE_SPRINT, "sprint_planning_or_execution"
        elif signals["is_hcip"] or signals["is_workspace"]:
            archetype, reason = cls.ARCHETYPE_RD, "strategic_or_architecture_rd"
        else:
            archetype, reason = cls.ARCHETYPE_OTHER, "non_hcip_personal_or_general"

        include_ws = archetype not in (cls.ARCHETYPE_WORKER, cls.ARCHETYPE_DUD)
        eligible_hcip = archetype in (
            cls.ARCHETYPE_RD,
            cls.ARCHETYPE_SPRINT,
        ) and (signals["is_hcip"] or archetype == cls.ARCHETYPE_RD)
        return {
            "chat_id": chat.chat_id,
            "archetype": archetype,
            "reason": reason,
            "turn_count": len(chat.turns),
            "is_hcip_related": signals["is_hcip"],
            "is_workspace_related": signals["is_workspace"],
            "include_in_workspace_chats": include_ws,
            "eligible_for_hcip_details": eligible_hcip,
        }

    @classmethod
    def classifyArchetype(cls, chat: Any) -> str:
        """Return canonical archetype slug ('rd', 'sprint', 'worker', 'dud', 'other')."""
        return str(cls.classifyChat(chat)["archetype"])

    @classmethod
    def summarizeCatalog(cls, chats: Sequence[Any]) -> Dict[str, Any]:
        """Classify chats and aggregate counts and chat_ids per archetype."""
        counts: Dict[str, int] = {k: 0 for k in cls.VALID_ARCHETYPES}
        by_archetype: Dict[str, List[str]] = {k: [] for k in cls.VALID_ARCHETYPES}
        records: List[Dict[str, Any]] = []
        for chat in chats:
            info = cls.classifyChat(chat)
            arch = info["archetype"]
            counts[arch] += 1
            by_archetype[arch].append(chat.chat_id)
            records.append(info)
        return {
            "total_chats": len(records),
            "counts": counts,
            "by_archetype": by_archetype,
            "records": records,
        }

    # Legacy snake_case 1-line compatibility aliases.
    classify_chat = classifyChat
    classify_archetype = classifyArchetype
    summarize_catalog = summarizeCatalog
    _is_dud_chat = _isDudChat
    _is_worker_chat = _isWorkerChat
    _is_sprint_chat = _isSprintChat
    _inspect_domain_signals = _inspectSignals
