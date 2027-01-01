"""Zero-CDN interactive HTML renderer for per-day cross-stream QS timelines."""

import datetime
import hashlib
import html
from typing import Any, Dict, List, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo


class DailyHtmlRenderer:
    """Renders standalone YYYY-MM-DD.html timelines and index.html navigation."""

    STREAM_COLORS: Dict[str, str] = {
        "gemini": "#2563eb",
        "gmail": "#dc2626",
        "gchat": "#059669",
        "bash": "#4b5563",
        "emacs": "#7c3aed",
        "chrome": "#d97706",
        "vlc": "#f97316",
        "youtube": "#e11d48",
        "location": "#0891b2",
        "health": "#10b981",
        "fitbit": "#0d9488",
        "pixel_watch": "#0284c7",
        "fit": "#0d9488",
        "nutrition": "#84cc16",
        "phone": "#65a30d",
        "org": "#9333ea",
        "journal": "#be185d",
        "amazon": "#ea580c",
        "books": "#b45309",
        "netflix": "#b91c1c",
        "gactivity": "#4f46e5",
        "hostmon": "#0369a1",
    }
    TIER_COLORS: Dict[str, str] = {
        "public": "#15803d",
        "personal": "#1d4ed8",
        "confidential": "#b45309",
        "sensitive": "#b91c1c",
    }
    MAX_BODY_CHARS = 420

    @classmethod
    def streamColor(cls, stream: str) -> str:
        """Return deterministic CSS color for stream with HSL hash fallback."""
        key = str(stream or "unknown").strip().lower() or "unknown"
        if key in cls.STREAM_COLORS:
            return cls.STREAM_COLORS[key]
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        hue = int(digest[:4], 16) % 360
        return f"hsl({hue}, 62%, 42%)"

    @classmethod
    def formatTime(cls, epoch_ms: int, tz: str = "America/Edmonton") -> str:
        """Format UTC epoch milliseconds as HH:MM:SS in the requested timezone."""
        ms = int(epoch_ms or 0)
        if ms <= 0:
            return "--:--:--"
        dt = datetime.datetime.fromtimestamp(
            ms / 1000.0, tz=datetime.timezone.utc
        ).astimezone(ZoneInfo(tz))
        return dt.strftime("%H:%M:%S")

    @classmethod
    def formatDuration(cls, duration_sec: float) -> str:
        """Format positive duration/dwell seconds as a compact badge string."""
        sec = max(0.0, float(duration_sec or 0.0))
        if sec <= 0.0:
            return ""
        if sec < 60.0:
            return f"{int(sec)}s" if sec >= 10.0 else f"{sec:.1f}s"
        total = int(round(sec))
        hours, rem = divmod(total, 3600)
        mins, secs = divmod(rem, 60)
        if hours > 0:
            return f"{hours}h {mins:02d}m"
        return f"{mins}m {secs:02d}s" if secs else f"{mins}m"

    @staticmethod
    def _css() -> str:
        """Return compact zero-CDN stylesheet shared by day and index pages."""
        return (
            ":root{--bg:#0f172a;--panel:#1e293b;--card:#111827;--ink:#f1f5f9;"
            "--muted:#94a3b8;--line:#334155}"
            "*{box-sizing:border-box}"
            "body{margin:0;font-family:system-ui,-apple-system,sans-serif;"
            "background:var(--bg);color:var(--ink);line-height:1.45}"
            ".wrap{max-width:1040px;margin:0 auto;padding:20px}"
            ".top{display:flex;flex-wrap:wrap;justify-content:space-between;"
            "align-items:center;gap:12px;border-bottom:1px solid var(--line);"
            "padding-bottom:14px;margin-bottom:16px}"
            "h1{margin:0;font-size:1.45rem}"
            ".meta{color:var(--muted);font-size:.9rem}"
            ".nav a{color:#93c5fd;text-decoration:none;margin-left:10px;"
            "padding:5px 10px;border:1px solid var(--line);border-radius:6px}"
            ".nav a:hover{background:var(--panel)}"
            ".banner{background:#3b1d1d;border:1px solid #991b1b;color:#fecaca;"
            "padding:10px 14px;border-radius:8px;margin-bottom:14px;font-size:.9rem}"
            ".bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;"
            "margin-bottom:16px}"
            ".pill{display:inline-flex;align-items:center;gap:6px;padding:5px 10px;"
            "border-radius:999px;border:1px solid var(--line);background:var(--panel);"
            "color:var(--ink);cursor:pointer;font-size:.82rem}"
            ".pill.off{opacity:.4;text-decoration:line-through}"
            ".dot{width:9px;height:9px;border-radius:50%;display:inline-block}"
            ".search{margin-left:auto;padding:6px 10px;border-radius:6px;"
            "border:1px solid var(--line);background:var(--card);color:var(--ink);"
            "min-width:210px}"
            ".list{display:flex;flex-direction:column;gap:10px}"
            ".ev{background:var(--card);border:1px solid var(--line);"
            "border-left:4px solid #64748b;border-radius:8px;padding:10px 14px}"
            ".ev.hidden{display:none}"
            ".ev-head{display:flex;flex-wrap:wrap;gap:8px;align-items:center;"
            "font-size:.84rem;margin-bottom:4px}"
            ".ts{font-family:ui-monospace,SFMono-Regular,monospace;color:#cbd5e1}"
            ".badge{padding:2px 7px;border-radius:5px;font-size:.75rem;"
            "font-weight:600;color:#fff}"
            ".badge.scope{background:#334155;color:#e2e8f0}"
            ".badge.dur{background:#0f766e;color:#ccfbf1}"
            ".ev-title{font-weight:600;margin:2px 0}"
            ".ev-body{margin:4px 0 0;color:#cbd5e1;font-size:.88rem;"
            "white-space:pre-wrap;word-break:break-word}"
            "table{width:100%;border-collapse:collapse;background:var(--card);"
            "border:1px solid var(--line);border-radius:8px;overflow:hidden}"
            "th,td{padding:10px 12px;border-bottom:1px solid var(--line);"
            "text-align:left;font-size:.9rem}"
            "th{background:var(--panel);color:var(--muted)}"
            "td a{color:#93c5fd;text-decoration:none;font-weight:600}"
        )

    @staticmethod
    def _dayScript() -> str:
        """Return inline zero-dependency JS for stream toggles and live search."""
        return (
            "(() => {"
            "const hidden = new Set();"
            "const cards = Array.from(document.querySelectorAll('.ev'));"
            "const search = document.getElementById('q');"
            "const countEl = document.getElementById('vis-count');"
            "function apply() {"
            "  const q = (search ? search.value : '').trim().toLowerCase();"
            "  let shown = 0;"
            "  for (const el of cards) {"
            "    const st = el.dataset.stream || '';"
            "    const txt = (el.textContent || '').toLowerCase();"
            "    const ok = !hidden.has(st) && (!q || txt.includes(q));"
            "    el.classList.toggle('hidden', !ok);"
            "    if (ok) shown += 1;"
            "  }"
            "  if (countEl) countEl.textContent = String(shown);"
            "}"
            "document.querySelectorAll('[data-toggle-stream]').forEach(btn => {"
            "  btn.addEventListener('click', () => {"
            "    const st = btn.dataset.toggleStream;"
            "    if (hidden.has(st)) { hidden.delete(st); btn.classList.remove('off'); }"
            "    else { hidden.add(st); btn.classList.add('off'); }"
            "    apply();"
            "  });"
            "});"
            "const allBtn = document.getElementById('btn-all');"
            "if (allBtn) allBtn.addEventListener('click', () => {"
            "  hidden.clear();"
            "  document.querySelectorAll('[data-toggle-stream]').forEach(b => b.classList.remove('off'));"
            "  apply();"
            "});"
            "const noneBtn = document.getElementById('btn-none');"
            "if (noneBtn) noneBtn.addEventListener('click', () => {"
            "  document.querySelectorAll('[data-toggle-stream]').forEach(b => {"
            "    hidden.add(b.dataset.toggleStream); b.classList.add('off');"
            "  });"
            "  apply();"
            "});"
            "if (search) search.addEventListener('input', apply);"
            "})();"
        )

    @classmethod
    def _renderNav(
        cls, prev_date: Optional[str], next_date: Optional[str]
    ) -> str:
        """Render Prev / Index / Next anchor bar for a day page."""
        parts: List[str] = ['<nav class="nav">']
        if prev_date:
            p = html.escape(prev_date, quote=True)
            parts.append(f'<a href="{p}.html">&larr; {p}</a>')
        parts.append('<a href="index.html">Index</a>')
        if next_date:
            n = html.escape(next_date, quote=True)
            parts.append(f'<a href="{n}.html">{n} &rarr;</a>')
        parts.append("</nav>")
        return "".join(parts)

    @classmethod
    def _renderRedactedBanner(cls, day_doc: Mapping[str, Any]) -> str:
        """Render safe redacted-count notice without leaking hidden text."""
        redacted = int(day_doc.get("redacted_count") or 0)
        if redacted <= 0:
            return ""
        max_tier = html.escape(str(day_doc.get("max_tier") or "personal"))
        by_stream = day_doc.get("redacted_by_stream") or {}
        detail = ", ".join(
            f"{html.escape(str(k))}: {int(v)}"
            for k, v in sorted(by_stream.items())
            if int(v) > 0
        )
        suffix = f" ({detail})" if detail else ""
        noun = "event" if redacted == 1 else "events"
        return (
            f'<div class="banner">Privacy gate active (--max-tier {max_tier}): '
            f"{redacted} {noun} hidden{suffix}.</div>"
        )

    @classmethod
    def _renderFilters(cls, stream_counts: Mapping[str, int]) -> str:
        """Render interactive stream toggle pills and search input toolbar."""
        pills: List[str] = [
            '<button id="btn-all" type="button" class="pill">All</button>',
            '<button id="btn-none" type="button" class="pill">None</button>',
        ]
        for st in sorted(stream_counts.keys()):
            col = cls.streamColor(st)
            esc_st = html.escape(st, quote=True)
            cnt = int(stream_counts[st])
            pills.append(
                f'<button type="button" class="pill" data-toggle-stream="{esc_st}">'
                f'<span class="dot" style="background:{col}"></span>'
                f"{esc_st} ({cnt})</button>"
            )
        pills.append(
            '<input id="q" class="search" type="search" placeholder="Filter events...">'
        )
        return f'<div class="bar">{"".join(pills)}</div>'

    @classmethod
    def _renderEventCard(cls, ev: Mapping[str, Any], tz: str) -> str:
        """Render one chronological event card with stream/scope/tier/dwell badges."""
        st = str(ev.get("stream") or "unknown")
        sc = str(ev.get("scope") or "")
        tier = str(ev.get("privacy_tier") or "personal")
        kind = str(ev.get("event_kind") or "event")
        col = cls.streamColor(st)
        tier_col = cls.TIER_COLORS.get(tier, "#475569")
        ts = cls.formatTime(int(ev.get("start_epoch_ms") or 0), tz=tz)
        dur = cls.formatDuration(float(ev.get("duration_sec") or 0.0))

        badges = [
            f'<span class="ts">{html.escape(ts)}</span>',
            f'<span class="badge" style="background:{col}">{html.escape(st)}</span>',
        ]
        if sc:
            badges.append(f'<span class="badge scope">{html.escape(sc)}</span>')
        badges.append(
            f'<span class="badge" style="background:{tier_col}">{html.escape(tier)}</span>'
        )
        if dur:
            badges.append(f'<span class="badge dur">{html.escape(dur)}</span>')
        badges.append(f'<span class="meta">{html.escape(kind)}</span>')

        title = str(ev.get("title") or "").strip()
        body = str(ev.get("text_body") or "").strip()
        if len(body) > cls.MAX_BODY_CHARS:
            body = body[: cls.MAX_BODY_CHARS - 3].rstrip() + "..."
        title_html = (
            f'<div class="ev-title">{html.escape(title)}</div>' if title else ""
        )
        body_html = (
            f'<div class="ev-body">{html.escape(body)}</div>' if body else ""
        )
        return (
            f'<article class="ev" style="border-left-color:{col}" '
            f'data-stream="{html.escape(st, quote=True)}" '
            f'data-scope="{html.escape(sc, quote=True)}" '
            f'data-tier="{html.escape(tier, quote=True)}">'
            f'<div class="ev-head">{"".join(badges)}</div>'
            f"{title_html}{body_html}</article>"
        )

    @classmethod
    def renderDay(
        cls,
        day_doc: Mapping[str, Any],
        *,
        tz: str = "America/Edmonton",
        prev_date: Optional[str] = None,
        next_date: Optional[str] = None,
        zero_tombstone: Optional[bool] = None,
    ) -> str:
        """Render a complete standalone HTML page for one YYYY-MM-DD timeline."""
        ymd = str(day_doc.get("date_ymd") or "")
        esc_ymd = html.escape(ymd)
        max_tier = html.escape(str(day_doc.get("max_tier") or "personal"))
        aud = str(day_doc.get("audience") or "").strip()
        zt = (
            bool(day_doc.get("zero_tombstone"))
            if zero_tombstone is None
            else bool(zero_tombstone)
        )
        events: Sequence[Mapping[str, Any]] = day_doc.get("events") or ()
        stream_counts = day_doc.get("stream_counts") or {}
        cards = [cls._renderEventCard(ev, tz=tz) for ev in events]
        body_list = (
            "".join(cards)
            if cards
            else '<p class="meta">No visible events for this day.</p>'
        )
        if zt:
            scope_lbl = f"audience: {html.escape(aud)}" if aud else f"max-tier: {max_tier}"
            meta_line = (
                f'<div class="meta">Showing <strong id="vis-count">{len(cards)}</strong> '
                f"events | {scope_lbl} | tz: {html.escape(tz)}</div>\n"
            )
            banner_html = ""
        else:
            meta_line = (
                f'<div class="meta">Showing <strong id="vis-count">{len(cards)}</strong> '
                f"of {int(day_doc.get('total_events') or len(cards))} events | "
                f"max-tier: {max_tier} | tz: {html.escape(tz)}</div>\n"
            )
            banner_html = cls._renderRedactedBanner(day_doc)
        h_open = "<" + "head>"
        h_close = "</" + "head>"
        s_open = "<" + "script>"
        s_close = "</" + "script>"
        return (
            "<!doctype html>\n"
            f'<html lang="en">\n{h_open}\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
            f"<title>QS Daily Timeline - {esc_ymd}</title>\n"
            f"<style>{cls._css()}</style>\n{h_close}\n<body>\n"
            '<div class="wrap">\n'
            '<header class="top">\n<div>\n'
            f"<h1>Daily Timeline: {esc_ymd}</h1>\n"
            f"{meta_line}"
            f"</div>\n{cls._renderNav(prev_date, next_date)}\n</header>\n"
            f"{banner_html}\n"
            f"{cls._renderFilters(stream_counts)}\n"
            f'<main class="list">{body_list}</main>\n'
            f"</div>\n{s_open}{cls._dayScript()}{s_close}\n</body>\n</html>\n"
        )

    @classmethod
    def renderIndex(
        cls,
        range_doc: Mapping[str, Any],
        *,
        tz: str = "America/Edmonton",
        zero_tombstone: Optional[bool] = None,
    ) -> str:
        """Render standalone index.html linking all generated daily timelines."""
        dates = list(reversed(range_doc.get("dates") or ()))
        days = range_doc.get("days") or {}
        max_tier = html.escape(str(range_doc.get("max_tier") or "personal"))
        aud = str(range_doc.get("audience") or "").strip()
        zt = (
            bool(range_doc.get("zero_tombstone"))
            if zero_tombstone is None
            else bool(zero_tombstone)
        )
        rows: List[str] = []
        for ymd in dates:
            d_doc = days.get(ymd) or {}
            vis = int(d_doc.get("visible_count") or 0)
            red = int(d_doc.get("redacted_count") or 0)
            sc_map = d_doc.get("stream_counts") or {}
            pills = " ".join(
                f'<span class="badge" style="background:{cls.streamColor(s)}">'
                f"{html.escape(s)}:{int(c)}</span>"
                for s, c in sorted(sc_map.items())
            )
            esc_d = html.escape(ymd, quote=True)
            if zt:
                rows.append(
                    f'<tr><td><a href="{esc_d}.html">{esc_d}</a></td>'
                    f"<td>{vis}</td><td>{pills or '-'}</td></tr>"
                )
            else:
                rows.append(
                    f'<tr><td><a href="{esc_d}.html">{esc_d}</a></td>'
                    f"<td>{vis}</td><td>{red}</td><td>{pills or '-'}</td></tr>"
                )
        colspan = "3" if zt else "4"
        tbl_body = (
            "".join(rows)
            if rows
            else f'<tr><td colspan="{colspan}" class="meta">No daily ledgers found.</td></tr>'
        )
        if zt:
            scope_lbl = f"audience: {html.escape(aud)}" if aud else f"max-tier: {max_tier}"
            meta_line = (
                f'<div class="meta">Days: {len(dates)} | '
                f"Visible: {int(range_doc.get('total_visible') or 0)} | "
                f"{scope_lbl} | tz: {html.escape(tz)}</div>\n"
            )
            thead = "<thead><tr><th>Date</th><th>Visible</th><th>Streams</th></tr></thead>"
        else:
            meta_line = (
                f'<div class="meta">Days: {len(dates)} | '
                f"Visible: {int(range_doc.get('total_visible') or 0)} | "
                f"Hidden: {int(range_doc.get('total_redacted') or 0)} | "
                f"max-tier: {max_tier} | tz: {html.escape(tz)}</div>\n"
            )
            thead = (
                "<thead><tr><th>Date</th><th>Visible</th>"
                "<th>Hidden</th><th>Streams</th></tr></thead>"
            )
        h_open = "<" + "head>"
        h_close = "</" + "head>"
        return (
            "<!doctype html>\n"
            f'<html lang="en">\n{h_open}\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
            "<title>QS Daily Timelines Index</title>\n"
            f"<style>{cls._css()}</style>\n{h_close}\n<body>\n"
            '<div class="wrap">\n'
            '<header class="top">\n<div>\n'
            "<h1>QS Daily Timelines</h1>\n"
            f"{meta_line}"
            "</div>\n</header>\n"
            f"<table>{thead}"
            f"<tbody>{tbl_body}</tbody></table>\n"
            "</div>\n</body>\n</html>\n"
        )
