"""Zero-CDN collapsible JSON and Raw/WYSIWYG Markdown HTML viewer for chats."""

import argparse
import html
import json
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
import webbrowser

from mxy import qs  # Paths
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs.takeout.gemini import catalog  # ChatCatalog


class ChatHtmlRenderer:
    """Renders any chat.json mirror into a self-contained interactive HTML page."""

    _BT = chr(96)
    _FENCE_RE = re.compile(rf"^({_BT}{{3,}})([A-Za-z0-9_.+-]*)\s*$")
    _ATX_RE = re.compile(r"^(#{1,6})\s+(.*)$")
    _HR_RE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")
    _UL_RE = re.compile(r"^\s*[-*+]\s+(.*)$")
    _OL_RE = re.compile(r"^\s*\d+\.\s+(.*)$")
    _TBL_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?(?:\s*\|\s*:?-{3,}:?)+\s*\|?\s*$")
    _INLINE_CODE_RE = re.compile(rf"{_BT}([^ {_BT}][^{_BT}]*?|[^\s{_BT}]){_BT}")
    _LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
    _BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
    _ITALIC_RE = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")
    _STRIKE_RE = re.compile(r"~~([^~]+)~~")
    _DIRECTIVE_HINTS = ("[FILE:", "[PATCH:", "[APPEND:", "[PROBE]", "[READ]", "[SPRINT")

    @staticmethod
    def _css() -> str:
        """Return compact zero-CDN stylesheet for turns, Markdown, and JSON tree."""
        return (
            ":root{--bg:#0f172a;--panel:#1e293b;--card:#111827;--ink:#f1f5f9;"
            "--muted:#94a3b8;--line:#334155;--acc:#38bdf8;--code:#0b1220}"
            "*{box-sizing:border-box}"
            "body{margin:0;font-family:system-ui,-apple-system,sans-serif;"
            "background:var(--bg);color:var(--ink);line-height:1.5}"
            ".wrap{max-width:1120px;margin:0 auto;padding:20px}"
            ".top{display:flex;flex-wrap:wrap;justify-content:space-between;gap:12px;"
            "border-bottom:1px solid var(--line);padding-bottom:14px;margin-bottom:16px}"
            "h1{margin:0;font-size:1.38rem}.meta{color:var(--muted);font-size:.86rem}"
            ".bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:12px 0}"
            ".btn{padding:5px 10px;border-radius:6px;border:1px solid var(--line);"
            "background:var(--panel);color:var(--ink);cursor:pointer;font-size:.82rem}"
            ".btn.on{background:#1d4ed8;border-color:#60a5fa;color:#fff}"
            ".turn{background:var(--card);border:1px solid var(--line);border-radius:10px;"
            "margin-bottom:16px;overflow:hidden}"
            ".th{display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:10px 14px;"
            "background:var(--panel);border-bottom:1px solid var(--line)}"
            ".tnum{font-weight:700;font-size:1rem;color:#93c5fd}"
            ".bdg{padding:2px 7px;border-radius:5px;font-size:.74rem;font-weight:600;"
            "background:#334155;color:#e2e8f0}"
            ".bdg.mdl{background:#1d4ed8;color:#fff}.bdg.sw{background:#0f766e;color:#ccfbf1}"
            ".bdg.rcpt{background:#4c1d95;color:#ede9fe}.bdg.gear{background:#b45309;color:#fff}"
            ".spacer{margin-left:auto}.tb{padding:12px 14px}"
            ".blk{margin-bottom:12px}.blbl{font-size:.76rem;text-transform:uppercase;"
            "letter-spacing:.05em;color:var(--muted);margin-bottom:4px;font-weight:700}"
            ".md-w h1,.md-w h2,.md-w h3,.md-w h4{margin:10px 0 6px;color:#e2e8f0}"
            ".md-w p{margin:6px 0}.md-w ul,.md-w ol{margin:6px 0;padding-left:22px}"
            ".md-w blockquote{margin:8px 0;padding:6px 12px;border-left:3px solid var(--acc);"
            "background:#162033;color:#cbd5e1}"
            ".md-w table{width:100%;border-collapse:collapse;margin:8px 0;font-size:.88rem}"
            ".md-w th,.md-w td{border:1px solid var(--line);padding:6px 8px;text-align:left}"
            ".md-w th{background:var(--panel)}"
            ".md-w pre,.md-r{background:var(--code);border:1px solid var(--line);"
            "border-radius:6px;padding:10px;overflow-x:auto;font-size:.84rem;"
            "font-family:ui-monospace,SFMono-Regular,monospace;white-space:pre-wrap;word-break:break-word}"
            ".md-w pre.code-dir{border-color:#0284c7}"
            ".md-w code{background:#1e293b;padding:1px 4px;border-radius:4px;"
            "font-family:ui-monospace,SFMono-Regular,monospace;font-size:.86em}"
            ".md-w pre code{background:none;padding:0}"
            ".md-w a{color:#7dd3fc}"
            ".turn[data-view='wysiwyg'] .md-r{display:none}"
            ".turn[data-view='raw'] .md-w{display:none}"
            "details.think{border:1px solid #3b2f63;background:#161329;border-radius:8px;"
            "padding:8px 10px;margin:8px 0 12px}"
            "details.think>summary{cursor:pointer;font-weight:600;color:#c4b5fd;font-size:.86rem}"
            ".jsec{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}"
            "details.jn{margin:3px 0 3px 14px;border-left:1px dashed var(--line);padding-left:8px}"
            "details.jn[data-depth='1']{margin-left:0}"
            "details.jn>summary{cursor:pointer;font-family:ui-monospace,SFMono-Regular,monospace;"
            "font-size:.84rem;list-style:disclosure-closed}"
            "details.jn[open]>summary{list-style:disclosure-open}"
            ".jl{margin:2px 0 2px 14px;font-family:ui-monospace,SFMono-Regular,monospace;font-size:.83rem}"
            ".jk{color:#93c5fd;font-weight:600;margin-right:6px}.jt{color:var(--muted);font-size:.78rem}"
            ".jv.j-str{color:#86efac}.jv.j-num{color:#fcd34d}.jv.j-bool{color:#f9a8d4}"
            ".jv.j-null,.jv.j-empty{color:#94a3b8}"
            ".jv-pre{margin:4px 0 0;background:var(--code);padding:8px;border-radius:6px;"
            "white-space:pre-wrap;word-break:break-word;font-size:.81rem;color:#cbd5e1}"
        )

    @staticmethod
    def _script() -> str:
        """Return inline zero-dependency JS for JSON depth and Markdown toggles."""
        return (
            "(() => {"
            "function setTurnView(el, mode) {"
            "  el.dataset.view = mode;"
            "  const btn = el.querySelector('[data-turn-toggle]');"
            "  if (btn) btn.textContent = mode === 'raw' ? 'WYSIWYG' : 'Raw Markdown';"
            "}"
            "function setGlobalView(mode) {"
            "  document.querySelectorAll('.turn').forEach(el => setTurnView(el, mode));"
            "  document.querySelectorAll('[data-global-view]').forEach(b => {"
            "    b.classList.toggle('on', b.dataset.globalView === mode);"
            "  });"
            "}"
            "document.querySelectorAll('[data-global-view]').forEach(b => {"
            "  b.addEventListener('click', () => setGlobalView(b.dataset.globalView));"
            "});"
            "document.querySelectorAll('[data-turn-toggle]').forEach(b => {"
            "  b.addEventListener('click', () => {"
            "    const t = b.closest('.turn');"
            "    if (!t) return;"
            "    setTurnView(t, t.dataset.view === 'raw' ? 'wysiwyg' : 'raw');"
            "  });"
            "});"
            "function setDepth(maxD) {"
            "  document.querySelectorAll('details.jn').forEach(d => {"
            "    const dep = Number(d.dataset.depth || 1);"
            "    d.open = maxD < 0 ? true : (maxD > 0 && dep <= maxD);"
            "  });"
            "}"
            "document.querySelectorAll('[data-json-depth]').forEach(b => {"
            "  b.addEventListener('click', () => setDepth(Number(b.dataset.jsonDepth)));"
            "});"
            "})();"
        )

    @classmethod
    def _inlineMd(cls, raw_text: str) -> str:
        """Escape HTML and render safe inline code, emphasis, strike, and links."""
        escaped = html.escape(raw_text, quote=False)
        codes: List[str] = []

        def _holdCode(m: re.Match[str]) -> str:
            idx = len(codes)
            codes.append(f"<code>{m.group(1)}</code>")
            return f"\x00CODE{idx}\x00"

        buf = cls._INLINE_CODE_RE.sub(_holdCode, escaped)
        buf = cls._LINK_RE.sub(
            lambda m: (
                f'<a href="{html.escape(m.group(2), quote=True)}" '
                f'rel="noopener noreferrer">{m.group(1)}</a>'
            ),
            buf,
        )
        buf = cls._BOLD_RE.sub(r"<strong>\1</strong>", buf)
        buf = cls._STRIKE_RE.sub(r"<del>\1</del>", buf)
        buf = cls._ITALIC_RE.sub(r"<em>\1</em>", buf)
        for idx, snippet in enumerate(codes):
            buf = buf.replace(f"\x00CODE{idx}\x00", snippet)
        return buf

    @classmethod
    def _parseFence(cls, lines: Sequence[str], start: int) -> Tuple[str, int]:
        """Consume a fenced code or WMC directive block starting at start."""
        m = cls._FENCE_RE.match(lines[start])
        assert m is not None
        tick_len = len(m.group(1))
        lang = m.group(2).strip()
        close_re = re.compile(rf"^{cls._BT}{{{tick_len},}}\s*$")
        body: List[str] = []
        idx = start + 1
        while idx < len(lines) and not close_re.match(lines[idx]):
            body.append(lines[idx])
            idx += 1
        if idx < len(lines):
            idx += 1
        raw_code = "\n".join(body)
        is_dir = any(h in raw_code for h in cls._DIRECTIVE_HINTS)
        cls_attr = ' class="code-dir"' if is_dir else ""
        lang_attr = f' data-lang="{html.escape(lang, quote=True)}"' if lang else ""
        return f"<pre{cls_attr}{lang_attr}><code>{html.escape(raw_code)}</code></pre>", idx

    @classmethod
    def _splitRow(cls, line: str) -> List[str]:
        """Split a Markdown pipe-table row into stripped cells."""
        stripped = line.strip()
        if stripped.startswith("|"):
            stripped = stripped[1:]
        if stripped.endswith("|"):
            stripped = stripped[:-1]
        return [c.strip() for c in stripped.split("|")]

    @classmethod
    def _parseTable(cls, lines: Sequence[str], start: int) -> Tuple[str, int]:
        """Consume a Markdown pipe table starting at start."""
        headers = cls._splitRow(lines[start])
        idx = start + 2
        rows: List[List[str]] = []
        while idx < len(lines) and "|" in lines[idx] and lines[idx].strip():
            rows.append(cls._splitRow(lines[idx]))
            idx += 1
        th_html = "".join(f"<th>{cls._inlineMd(h)}</th>" for h in headers)
        tr_parts = [
            "<tr>" + "".join(f"<td>{cls._inlineMd(c)}</td>" for c in r) + "</tr>"
            for r in rows
        ]
        return f"<table><thead><tr>{th_html}</tr></thead><tbody>{''.join(tr_parts)}</tbody></table>", idx

    @classmethod
    def _parseList(cls, lines: Sequence[str], start: int, ordered: bool) -> Tuple[str, int]:
        """Consume consecutive unordered or ordered list items."""
        rx = cls._OL_RE if ordered else cls._UL_RE
        tag = "ol" if ordered else "ul"
        items: List[str] = []
        idx = start
        while idx < len(lines):
            m = rx.match(lines[idx])
            if not m:
                break
            items.append(f"<li>{cls._inlineMd(m.group(1).strip())}</li>")
            idx += 1
        return f"<{tag}>{''.join(items)}</{tag}>", idx

    @classmethod
    def renderMarkdown(cls, text: str) -> str:
        """Safely render CommonMark subset to HTML with zero external CDNs."""
        raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
        if not raw.strip():
            return '<p class="meta">(empty)</p>'
        lines = raw.split("\n")
        out: List[str] = []
        idx = 0
        n = len(lines)
        while idx < n:
            ln = lines[idx]
            if not ln.strip():
                idx += 1
                continue
            if cls._FENCE_RE.match(ln):
                blk, idx = cls._parseFence(lines, idx)
                out.append(blk)
                continue
            m_atx = cls._ATX_RE.match(ln)
            if m_atx:
                lvl = len(m_atx.group(1))
                out.append(f"<h{lvl}>{cls._inlineMd(m_atx.group(2).strip())}</h{lvl}>")
                idx += 1
                continue
            if cls._HR_RE.match(ln):
                out.append("<hr>")
                idx += 1
                continue
            if "|" in ln and (idx + 1) < n and cls._TBL_SEP_RE.match(lines[idx + 1]):
                blk, idx = cls._parseTable(lines, idx)
                out.append(blk)
                continue
            if ln.lstrip().startswith(">"):
                q_lines: List[str] = []
                while idx < n and lines[idx].lstrip().startswith(">"):
                    q_lines.append(lines[idx].lstrip()[1:].lstrip())
                    idx += 1
                out.append(f"<blockquote>{cls._inlineMd(' '.join(q_lines))}</blockquote>")
                continue
            if cls._UL_RE.match(ln):
                blk, idx = cls._parseList(lines, idx, ordered=False)
                out.append(blk)
                continue
            if cls._OL_RE.match(ln):
                blk, idx = cls._parseList(lines, idx, ordered=True)
                out.append(blk)
                continue
            p_lines: List[str] = []
            while idx < n and lines[idx].strip():
                cur = lines[idx]
                if (
                    cls._FENCE_RE.match(cur)
                    or cls._ATX_RE.match(cur)
                    or cls._HR_RE.match(cur)
                    or cls._UL_RE.match(cur)
                    or cls._OL_RE.match(cur)
                    or cur.lstrip().startswith(">")
                ):
                    break
                p_lines.append(cur.strip())
                idx += 1
            out.append(f"<p>{cls._inlineMd(' '.join(p_lines))}</p>")
        return "\n".join(out)

    @classmethod
    def renderJsonNode(
        cls,
        value: Any,
        *,
        key: str = "chat",
        depth: int = 1,
        open_depth: int = 1,
    ) -> str:
        """Recursively render JSON data as per-level collapsible details nodes."""
        esc_k = html.escape(str(key))
        is_open = " open" if depth <= open_depth else ""
        if isinstance(value, Mapping):
            if not value:
                return f'<div class="jl"><span class="jk">{esc_k}:</span><span class="jv j-empty">{{}}</span></div>'
            children = "".join(
                cls.renderJsonNode(v, key=str(k), depth=depth + 1, open_depth=open_depth)
                for k, v in value.items()
            )
            return (
                f'<details class="jn" data-depth="{depth}"{is_open}>'
                f'<summary><span class="jk">{esc_k}</span> '
                f'<span class="jt">{{{len(value)} keys}}</span></summary>'
                f'<div class="jb">{children}</div></details>'
            )
        if isinstance(value, (list, tuple)):
            if not value:
                return f'<div class="jl"><span class="jk">{esc_k}:</span><span class="jv j-empty">[]</span></div>'
            children = "".join(
                cls.renderJsonNode(v, key=f"[{i}]", depth=depth + 1, open_depth=open_depth)
                for i, v in enumerate(value)
            )
            return (
                f'<details class="jn" data-depth="{depth}"{is_open}>'
                f'<summary><span class="jk">{esc_k}</span> '
                f'<span class="jt">[{len(value)} items]</span></summary>'
                f'<div class="jb">{children}</div></details>'
            )
        if isinstance(value, bool):
            lbl = "true" if value else "false"
            return f'<div class="jl"><span class="jk">{esc_k}:</span><span class="jv j-bool">{lbl}</span></div>'
        if value is None:
            return f'<div class="jl"><span class="jk">{esc_k}:</span><span class="jv j-null">null</span></div>'
        if isinstance(value, (int, float)):
            return f'<div class="jl"><span class="jk">{esc_k}:</span><span class="jv j-num">{value}</span></div>'
        s_val = str(value)
        if len(s_val) > 140 or "\n" in s_val:
            prev = html.escape(" ".join(s_val.split())[:72])
            return (
                f'<details class="jn j-str" data-depth="{depth}">'
                f'<summary><span class="jk">{esc_k}</span> '
                f'<span class="jt">"{prev}..." ({len(s_val)} chars)</span></summary>'
                f'<pre class="jv-pre">{html.escape(s_val)}</pre></details>'
            )
        return (
            f'<div class="jl"><span class="jk">{esc_k}:</span>'
            f'<span class="jv j-str">"{html.escape(s_val)}"</span></div>'
        )

    @staticmethod
    def _stopwatchBadges(turn: Mapping[str, Any]) -> List[str]:
        """Compute compact stopwatch and thinking-duration badges for one turn."""
        badges: List[str] = []
        sw = turn.get("stopwatch") if isinstance(turn.get("stopwatch"), Mapping) else {}
        get_ms = lambda k: turn.get(k) if turn.get(k) is not None else sw.get(k)
        sent = get_ms("sent_at_ms")
        first = get_ms("first_chunk_at_ms")
        comp = get_ms("completed_at_ms")
        if sent and first and int(first) >= int(sent):
            badges.append(f"TTFT {(int(first) - int(sent)) / 1000.0:.1f}s")
        if first and comp and int(comp) >= int(first):
            badges.append(f"Stream {(int(comp) - int(first)) / 1000.0:.1f}s")
        elif sent and comp and int(comp) >= int(sent):
            badges.append(f"Total {(int(comp) - int(sent)) / 1000.0:.1f}s")
        th_sec = turn.get("thought_duration_sec")
        if th_sec is not None and float(th_sec) > 0.0:
            badges.append(f"Thought {float(th_sec):.1f}s")
        return [f'<span class="bdg sw">{html.escape(b)}</span>' for b in badges]

    @staticmethod
    def _receiptBadges(turn: Mapping[str, Any]) -> List[str]:
        """Build source, attachment, emitted-file, and token badges for a turn."""
        badges: List[str] = []
        src = str(turn.get("capture_source") or "").strip()
        if src:
            badges.append(f'<span class="bdg rcpt">{html.escape(src)}</span>')
        tot_tok = turn.get("total_tokens")
        if tot_tok is not None and int(tot_tok) > 0:
            badges.append(f'<span class="bdg">{int(tot_tok):,} tok</span>')
        prompt = turn.get("prompt") if isinstance(turn.get("prompt"), Mapping) else {}
        atts = prompt.get("attachments") or turn.get("attachments") or ()
        if atts:
            badges.append(f'<span class="bdg rcpt">{len(atts)} att</span>')
        resp = turn.get("response") if isinstance(turn.get("response"), Mapping) else {}
        emitted = resp.get("emitted_files") or turn.get("emitted_files") or ()
        if emitted:
            badges.append(f'<span class="bdg rcpt">{len(emitted)} files</span>')
        return badges

    @classmethod
    def _dualMdBlock(cls, label: str, md_text: str) -> str:
        """Render paired WYSIWYG and Raw Markdown containers for a turn part."""
        return (
            f'<div class="blk"><div class="blbl">{html.escape(label)}</div>'
            f'<div class="md-w">{cls.renderMarkdown(md_text)}</div>'
            f'<pre class="md-r">{html.escape(str(md_text or ""))}</pre></div>'
        )

    @classmethod
    def _renderTurn(cls, turn: Mapping[str, Any], seq: int) -> str:
        """Render one prominent turn card with badges, thinking, and toggles."""
        t_idx = int(turn.get("turn_index") or seq)
        ts = str(turn.get("timestamp_utc") or turn.get("date_ymd") or "")
        model_slug = str(turn.get("model_slug") or turn.get("model") or "").strip()
        prompt_obj = turn.get("prompt") if isinstance(turn.get("prompt"), Mapping) else {}
        resp_obj = turn.get("response") if isinstance(turn.get("response"), Mapping) else {}
        gear = str(prompt_obj.get("prompt_gear") or turn.get("prompt_gear") or "").strip()
        p_md = str(prompt_obj.get("markdown") if "markdown" in prompt_obj else (turn.get("prompt_markdown") or ""))
        r_md = str(resp_obj.get("markdown") if "markdown" in resp_obj else (turn.get("response_markdown") or ""))
        th_md = str(turn.get("thinking_markdown") or "").strip()

        head_parts = [f'<span class="tnum">Turn {t_idx}</span>']
        if ts:
            head_parts.append(f'<span class="meta">{html.escape(ts)}</span>')
        if model_slug:
            head_parts.append(f'<span class="bdg mdl">{html.escape(model_slug)}</span>')
        if gear:
            head_parts.append(f'<span class="bdg gear">{html.escape(gear)}</span>')
        head_parts.extend(cls._stopwatchBadges(turn))
        head_parts.extend(cls._receiptBadges(turn))
        head_parts.append(
            '<button type="button" class="btn spacer" data-turn-toggle="1">Raw Markdown</button>'
        )

        think_html = ""
        if th_md:
            th_sec = turn.get("thought_duration_sec")
            th_lbl = f"Thinking Trace ({float(th_sec):.1f}s)" if th_sec else "Thinking Trace"
            think_html = (
                f'<details class="think"><summary>{html.escape(th_lbl)}</summary>'
                f'<div class="md-w">{cls.renderMarkdown(th_md)}</div>'
                f'<pre class="md-r">{html.escape(th_md)}</pre></details>'
            )

        return (
            f'<article class="turn" data-turn="{t_idx}" data-view="wysiwyg">'
            f'<header class="th">{"".join(head_parts)}</header>'
            f'<div class="tb">{cls._dualMdBlock("Prompt", p_md)}'
            f'{think_html}{cls._dualMdBlock("Response", r_md)}</div></article>'
        )

    @classmethod
    def loadChatDict(cls, source_path: str | Path) -> Dict[str, Any]:
        """Load chat.json dictionary, dereferencing direct JSON pointers if needed."""
        fp = Path(source_path).expanduser().resolve()
        raw = json.loads(fp.read_text(encoding="utf-8"))
        if not isinstance(raw, Mapping):
            raise ValueError(f"Expected JSON object in {fp}, got {type(raw).__name__}.")
        if "turns" not in raw and raw.get("canonical_rel_path"):
            target = (fp.parent / str(raw["canonical_rel_path"])).resolve()
            if target.is_file():
                raw = json.loads(target.read_text(encoding="utf-8"))
        return dict(raw)

    @classmethod
    def _collectCandidates(
        cls, paths: Any, account: Optional[str] = None
    ) -> Dict[str, Dict[str, Any]]:
        """Collect available mirror chat.json and Tier-2 chats/*.json candidates."""
        accounts = [account] if account else catalog.ChatCatalog.discoverAccounts(paths)
        found: Dict[str, Dict[str, Any]] = {}
        direct_root = paths.dataDir() / "gemini" / "mirrors"
        if direct_root.is_dir():
            for child in sorted(direct_root.iterdir(), key=lambda p: p.name):
                cj = child / "chat.json"
                if child.is_dir() and cj.is_file():
                    found[child.name.lower()] = {"chat_id": child.name.lower(), "path": cj, "account": "", "kind": "mirror"}
        for acct in accounts:
            m_root = paths.chatMirrorsDir(acct)
            if m_root.is_dir():
                for child in sorted(m_root.iterdir(), key=lambda p: p.name):
                    cj = child / "chat.json"
                    if child.is_dir() and cj.is_file():
                        found[child.name.lower()] = {"chat_id": child.name.lower(), "path": cj, "account": acct, "kind": "mirror"}
            c_root = paths.streamDir(qs.Paths.STREAM_GEMINI, acct) / "chats"
            if c_root.is_dir():
                for cj in sorted(c_root.glob("*/*.json")):
                    cid = cj.stem.lower()
                    found.setdefault(cid, {"chat_id": cid, "path": cj, "account": acct, "kind": "tier2"})
        return found

    @classmethod
    def resolveSource(
        cls, paths: Any, selector: str, account: Optional[str] = None
    ) -> Dict[str, Any]:
        """Resolve a chat.json file path, latest, @chat:id, exact ID, or prefix."""
        raw = str(selector or "").strip()
        if not raw:
            raise ValueError("Provide a chat_id, 'latest', or path to chat.json.")
        cand_p = Path(raw).expanduser()
        if cand_p.is_file():
            cid = cand_p.parent.name if cand_p.name == "chat.json" else cand_p.stem
            return {"chat_id": cid.lower(), "path": cand_p.resolve(), "account": account or "", "kind": "file"}
        if cand_p.is_dir() and (cand_p / "chat.json").is_file():
            return {"chat_id": cand_p.name.lower(), "path": (cand_p / "chat.json").resolve(), "account": account or "", "kind": "file"}

        norm = raw[6:].strip().lower() if raw.lower().startswith("@chat:") else raw.lower()
        cands = cls._collectCandidates(paths, account=account)
        if not cands:
            raise ValueError(f"Chat or JSON path not found: {selector!r}")
        if norm == "latest":
            try:
                listed = catalog.ChatCatalog.listChats(paths=paths, account=account, limit=1)
                top_chats = listed.get("chats") or ()
                if top_chats and str(top_chats[0].get("chat_id") or "").lower() in cands:
                    return cands[str(top_chats[0]["chat_id"]).lower()]
            except Exception:
                pass
            return max(cands.values(), key=lambda c: (c["path"].stat().st_mtime, c["chat_id"]))
        if norm in cands:
            return cands[norm]
        pref = [c for cid, c in sorted(cands.items()) if cid.startswith(norm)]
        if len(pref) == 1:
            return pref[0]
        if len(pref) > 1:
            names = ", ".join(c["chat_id"] for c in pref[:5])
            raise ValueError(f"Ambiguous chat prefix {selector!r}; matches: {names}")
        raise ValueError(f"Chat or JSON path not found: {selector!r}")

    @classmethod
    def renderHtml(
        cls,
        chat_doc: Mapping[str, Any],
        *,
        source_label: str = "",
    ) -> str:
        """Render a complete standalone HTML page for a chat.json dictionary."""
        cid = str(chat_doc.get("chat_id") or "chat")
        title = str(chat_doc.get("title") or cid)
        turns = list(chat_doc.get("turns") or ())
        acct = str(chat_doc.get("account") or "")
        prov = str(chat_doc.get("provider") or "gemini")
        turn_cards = "".join(
            cls._renderTurn(t, i) for i, t in enumerate(turns, start=1) if isinstance(t, Mapping)
        )
        if not turn_cards:
            turn_cards = '<p class="meta">No turns found in JSON payload.</p>'
        meta_bits = [f"chat_id: {cid}", f"turns: {len(turns)}", f"provider: {prov}"]
        if acct:
            meta_bits.append(f"account: {acct}")
        if source_label:
            meta_bits.append(f"source: {source_label}")
        json_tree = cls.renderJsonNode(chat_doc, key="chat", depth=1, open_depth=1)
        return (
            "<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n"
            f"<title>{html.escape(title)} - QS Chat Viewer</title>\n"
            f"<style>{cls._css()}</style>\n</head>\n<body>\n<div class=\"wrap\">\n"
            "<header class=\"top\"><div>\n"
            f"<h1>{html.escape(title)}</h1>\n"
            f"<div class=\"meta\">{html.escape(' | '.join(meta_bits))}</div>\n"
            "</div>\n<div class=\"bar\">"
            '<button type="button" class="btn on" data-global-view="wysiwyg">WYSIWYG</button>'
            '<button type="button" class="btn" data-global-view="raw">Raw Markdown</button>'
            "</div>\n</header>\n"
            f"<section class=\"turns\">{turn_cards}</section>\n"
            "<section class=\"jsec\">\n<div class=\"bar\"><strong>JSON Tree</strong>"
            '<button type="button" class="btn" data-json-depth="0">Collapse All</button>'
            '<button type="button" class="btn" data-json-depth="-1">Expand All</button>'
            '<button type="button" class="btn" data-json-depth="1">Depth 1</button>'
            '<button type="button" class="btn" data-json-depth="2">Depth 2</button>'
            '<button type="button" class="btn" data-json-depth="3">Depth 3</button>'
            f"</div>\n{json_tree}\n</section>\n"
            f"</div>\n<script>{cls._script()}</script>\n</body>\n</html>\n"
        )

    @staticmethod
    def openBrowser(
        html_path: Path, opener_fn: Optional[Callable[[str], Any]] = None
    ) -> bool:
        """Open rendered HTML path in the user's browser via injectable opener."""
        uri = html_path.resolve().as_uri()
        fn = opener_fn if opener_fn is not None else webbrowser.open
        return bool(fn(uri))

    @classmethod
    def renderToFile(
        cls,
        paths: Any,
        selector: str,
        *,
        output_path: Optional[str | Path] = None,
        account: Optional[str] = None,
        open_browser: bool = False,
        opener_fn: Optional[Callable[[str], Any]] = None,
    ) -> Dict[str, Any]:
        """Resolve chat JSON, render self-contained HTML, and write atomically."""
        resolved = cls.resolveSource(paths, selector, account=account)
        chat_doc = cls.loadChatDict(resolved["path"])
        cid = str(chat_doc.get("chat_id") or resolved["chat_id"] or "chat").lower()
        safe_cid = re.sub(r"[^A-Za-z0-9_.-]+", "_", cid).strip(".") or "chat"
        out_p = (
            Path(output_path).expanduser().resolve()
            if output_path is not None and str(output_path).strip()
            else (paths.bundlesDir() / "chat_html" / f"{safe_cid}.html").resolve()
        )
        src_rel = paths.lexicalRel(resolved["path"])
        html_body = cls.renderHtml(chat_doc, source_label=src_rel)
        workspace.AtomicFileWriter.write_text_atomic(out_p, html_body)
        opened = cls.openBrowser(out_p, opener_fn=opener_fn) if open_browser else False
        return {
            "chat_id": cid,
            "title": str(chat_doc.get("title") or cid),
            "turn_count": len(chat_doc.get("turns") or ()),
            "source_path": str(resolved["path"]),
            "source_rel": src_rel,
            "output_path": str(out_p),
            "output_rel": paths.lexicalRel(out_p),
            "bytes": len(html_body.encode("utf-8")),
            "opened": opened,
        }

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register the qs chat html subcommand on a subparsers group."""
        p_html = sub.add_parser(
            "html",
            help="Render any chat.json mirror into a collapsible zero-CDN HTML viewer.",
        )
        p_html.add_argument(
            "target",
            metavar="CHAT_ID_OR_JSON_PATH",
            help="Chat ID, prefix, 'latest', @chat:id, or path to chat.json.",
        )
        p_html.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_html.add_argument("-o", "--output", default=None, metavar="OUT.html")
        p_html.add_argument("--open", action="store_true", dest="open_browser")
        p_html.add_argument("--json", action="store_true", dest="as_json")
        return p_html

    @classmethod
    def runCli(
        cls,
        paths: Any,
        args: argparse.Namespace,
        *,
        opener_fn: Optional[Callable[[str], Any]] = None,
    ) -> int:
        """Execute qs chat html and print JSON or concise Output receipt."""
        res = cls.renderToFile(
            paths,
            selector=str(getattr(args, "target", "") or ""),
            output_path=getattr(args, "output", None),
            account=getattr(args, "account", None),
            open_browser=bool(getattr(args, "open_browser", False)),
            opener_fn=opener_fn,
        )
        if bool(getattr(args, "as_json", False)):
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(
                f"[CHAT-HTML] chat_id={res['chat_id']} | turns={res['turn_count']} "
                f"| bytes={res['bytes']:,}"
            )
            print(f"  Output: {res['output_rel']}")
        return 0
