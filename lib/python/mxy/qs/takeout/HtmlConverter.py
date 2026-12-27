"""Stdlib HTMLParser-backed HTML-to-Markdown converter for Google Takeout."""

import html.parser
import re
from typing import Any, Dict, List, Optional, Tuple


class _DomBuilder(html.parser.HTMLParser):
    """Lightweight HTML5-tolerant DOM tree builder for HTML fragments."""

    VOID_TAGS = frozenset({"br", "hr", "img", "input", "meta", "link"})

    def __init__(self) -> None:
        """Initialize root container and parser element stack."""
        super().__init__(convert_charrefs=True)
        self.root: Dict[str, Any] = {"tag": "root", "attrs": {}, "children": []}
        self._stack: List[Dict[str, Any]] = [self.root]

    def handle_starttag(
        self, tag: str, attrs: List[Tuple[str, Optional[str]]]
    ) -> None:
        """Push non-void opening HTML element onto active DOM stack."""
        low = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs if k}
        node: Dict[str, Any] = {"tag": low, "attrs": attr_map, "children": []}
        self._stack[-1]["children"].append(node)
        if low not in self.VOID_TAGS:
            self._stack.append(node)

    def handle_startendtag(
        self, tag: str, attrs: List[Tuple[str, Optional[str]]]
    ) -> None:
        """Append self-closing HTML element to current parent children."""
        low = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs if k}
        node: Dict[str, Any] = {"tag": low, "attrs": attr_map, "children": []}
        self._stack[-1]["children"].append(node)

    def handle_endtag(self, tag: str) -> None:
        """Unwind parser stack up to the nearest matching open tag."""
        low = tag.lower()
        if low in self.VOID_TAGS:
            return
        for idx in range(len(self._stack) - 1, 0, -1):
            if self._stack[idx]["tag"] == low:
                del self._stack[idx : ]
                break

    def handle_data(self, data: str) -> None:
        """Coalesce consecutive character data into active parent children."""
        if not data:
            return
        children = self._stack[-1]["children"]
        if children and isinstance(children[-1], str):
            children[-1] += data
        else:
            children.append(data)


class HtmlConverter:
    """Converts Google Takeout HTML fragments into CommonMark/GFM Markdown."""

    HEADING_LEVELS: Dict[str, int] = {
        "h1": 1,
        "h2": 2,
        "h3": 3,
        "h4": 4,
        "h5": 5,
        "h6": 6,
    }
    BLOCK_TAGS = frozenset(
        {
            "p",
            "pre",
            "ul",
            "ol",
            "table",
            "blockquote",
            "hr",
            "div",
            "aside",
            "main",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
        }
    )
    BACKTICK_RUN_RE = re.compile(r"`+")
    EXCESS_BLANK_RE = re.compile(r"\n{3,}")

    @classmethod
    def chooseCodeFence(cls, code_text: str) -> str:
        """Return a backtick fence strictly longer than any inner run."""
        runs = [
            len(m.group(0)) for m in cls.BACKTICK_RUN_RE.finditer(code_text)
        ]
        longest = max(runs, default=0)
        return "`" * max(3, longest + 1)

    @classmethod
    def formatInlineCode(cls, text: str) -> str:
        """Wrap inline code in single or multi-backtick spans safely."""
        cleaned = text.replace("\n", " ")
        runs = [len(m.group(0)) for m in cls.BACKTICK_RUN_RE.finditer(cleaned)]
        if not runs:
            return f"`{cleaned}`"
        ticks = "`" * (max(runs) + 1)
        pad = " " if (cleaned.startswith("`") or cleaned.endswith("`")) else ""
        return f"{ticks}{pad}{cleaned}{pad}{ticks}"

    @classmethod
    def _collectPlainText(cls, node: Any) -> str:
        """Extract raw concatenated text inside node without escaping."""
        if isinstance(node, str):
            return node
        if node["tag"] == "br":
            return "\n"
        return "".join(cls._collectPlainText(c) for c in node["children"])

    @classmethod
    def _renderInlineChildren(cls, children: List[Any]) -> str:
        """Render inline child nodes into normalized Markdown prose."""
        parts = [
            cls._renderNode(child, list_depth=0, inline_context=True)
            for child in children
        ]
        raw = "".join(parts).replace("\xa0", " ")
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.split("\n")]
        return "\n".join(lines).strip()

    @classmethod
    def _renderPre(cls, node: Dict[str, Any]) -> str:
        """Render pre/code blocks with length-safe backtick fences."""
        lang = ""
        for child in node["children"]:
            if isinstance(child, dict) and child["tag"] == "code":
                cls_attr = child["attrs"].get("class", "")
                m_lang = re.search(r"language-([A-Za-z0-9_+-]+)", cls_attr)
                if m_lang:
                    lang = m_lang.group(1)
                break
        code_body = cls._collectPlainText(node).replace("\r\n", "\n")
        if code_body.startswith("\n"):
            code_body = code_body[1 : ]
        code_body = code_body.rstrip("\n")
        fence = cls.chooseCodeFence(code_body)
        return f"\n\n{fence}{lang}\n{code_body}\n{fence}\n\n"

    @classmethod
    def _renderListItem(
        cls,
        child: Dict[str, Any],
        indent: str,
        bullet: str,
        list_depth: int,
        ordered: bool,
    ) -> str:
        """Render one li element including nested lists and code blocks."""
        lead_nodes: List[Any] = []
        blocks: List[str] = []
        cont_indent = indent + ("   " if ordered else "  ")

        for li_child in child["children"]:
            if isinstance(li_child, dict) and li_child["tag"] in ("ul", "ol"):
                if lead_nodes:
                    lead_txt = cls._renderInlineChildren(lead_nodes)
                    if lead_txt:
                        blocks.insert(0, lead_txt)
                    lead_nodes = []
                nested = cls._renderList(
                    li_child,
                    list_depth=list_depth + 1,
                    ordered=(li_child["tag"] == "ol"),
                ).strip("\n")
                if nested:
                    blocks.append(nested)
            elif isinstance(li_child, dict) and li_child["tag"] == "pre":
                if lead_nodes:
                    lead_txt = cls._renderInlineChildren(lead_nodes)
                    if lead_txt:
                        blocks.append(lead_txt)
                    lead_nodes = []
                pre_md = cls._renderPre(li_child).strip("\n")
                indented = "\n".join(
                    (cont_indent + ln if ln else "")
                    for ln in pre_md.split("\n")
                )
                blocks.append(indented)
            elif isinstance(li_child, dict) and li_child["tag"] == "p":
                p_txt = cls._renderInlineChildren(li_child["children"])
                if p_txt:
                    blocks.append(p_txt)
            else:
                lead_nodes.append(li_child)

        if lead_nodes:
            rem_txt = cls._renderInlineChildren(lead_nodes)
            if rem_txt:
                blocks.append(rem_txt)
        if not blocks:
            return f"{indent}{bullet}".rstrip()

        line_parts = [f"{indent}{bullet}{blocks[0]}"]
        for extra_blk in blocks[1 : ]:
            if extra_blk.lstrip().startswith(("- ", "1. ", "`")):
                line_parts.append(extra_blk)
            else:
                line_parts.append(f"{cont_indent}{extra_blk}")
        return "\n".join(line_parts)

    @classmethod
    def _renderList(
        cls, node: Dict[str, Any], list_depth: int, ordered: bool
    ) -> str:
        """Render ul/ol lists with nested sublist indentation."""
        items_out: List[str] = []
        indent = "  " * list_depth
        item_num = int(node["attrs"].get("start") or 1) if ordered else 1

        for child in node["children"]:
            if not isinstance(child, dict) or child["tag"] != "li":
                continue
            bullet = f"{item_num}. " if ordered else "- "
            item_num += 1
            items_out.append(
                cls._renderListItem(child, indent, bullet, list_depth, ordered)
            )

        if not items_out:
            return ""
        body = "\n".join(items_out)
        return f"\n{body}\n" if list_depth > 0 else f"\n\n{body}\n\n"

    @classmethod
    def _collectTableRows(
        cls, node: Dict[str, Any], rows: List[Tuple[bool, List[Tuple[str, str]]]]
    ) -> None:
        """Collect (is_header_row, [(cell_md, align), ...]) from table nodes."""
        for child in node["children"]:
            if not isinstance(child, dict):
                continue
            tag = child["tag"]
            if tag in ("thead", "tbody", "tfoot"):
                cls._collectTableRows(child, rows)
            elif tag == "tr":
                cells: List[Tuple[str, str]] = []
                has_th = False
                for cell_node in child["children"]:
                    if not isinstance(cell_node, dict) or cell_node[
                        "tag"
                    ] not in ("th", "td"):
                        continue
                    if cell_node["tag"] == "th":
                        has_th = True
                    align = cell_node["attrs"].get("align", "").strip().lower()
                    cell_txt = cls._renderInlineChildren(cell_node["children"])
                    cell_txt = (
                        cell_txt.replace("\n", " ").replace("|", "\\|").strip()
                    )
                    cells.append((cell_txt, align))
                if cells:
                    rows.append((has_th, cells))

    @classmethod
    def _renderTable(cls, node: Dict[str, Any]) -> str:
        """Render an HTML table into a GFM pipe table."""
        rows: List[Tuple[bool, List[Tuple[str, str]]]] = []
        cls._collectTableRows(node, rows)
        if not rows:
            return ""

        col_count = max(len(cells) for _, cells in rows)
        header_cells = rows[0][1]
        align_map = {"center": ":---:", "right": "---:", "left": ":---"}
        aligns = [
            align_map.get(
                header_cells[c_idx][1] if c_idx < len(header_cells) else "",
                "---",
            )
            for c_idx in range(col_count)
        ]

        def _fmtRow(cells: List[Tuple[str, str]]) -> str:
            padded = [
                (cells[i][0] if i < len(cells) else "")
                for i in range(col_count)
            ]
            return "| " + " | ".join(padded) + " |"

        out_lines = [_fmtRow(header_cells), "| " + " | ".join(aligns) + " |"]
        for _, data_cells in rows[1 : ]:
            out_lines.append(_fmtRow(data_cells))
        return "\n\n" + "\n".join(out_lines) + "\n\n"

    @classmethod
    def _renderInlineTag(
        cls, node: Dict[str, Any]
    ) -> Optional[str]:
        """Render inline formatting, code, anchor, and image tags."""
        tag = node["tag"]
        children = node["children"]
        if tag == "br":
            return "\n"
        if tag == "hr":
            return "\n\n---\n\n"
        if tag == "code":
            code_txt = cls._collectPlainText(node)
            return cls.formatInlineCode(code_txt) if code_txt else ""
        if tag in ("strong", "b"):
            inner = cls._renderInlineChildren(children)
            return f"**{inner}**" if inner else ""
        if tag in ("em", "i"):
            inner = cls._renderInlineChildren(children)
            return f"*{inner}*" if inner else ""
        if tag == "a":
            href = node["attrs"].get("href", "").strip()
            label = cls._renderInlineChildren(children)
            if not href or href.lower().startswith("javascript:"):
                return label
            if not label or label == href:
                return href
            return f"[{label}]({href})"
        if tag == "img":
            src = node["attrs"].get("src", "").strip()
            if not src or src.startswith("about:"):
                return ""
            alt = node["attrs"].get("alt", "").strip()
            return f"![{alt}]({src})"
        return None

    @classmethod
    def _renderNode(
        cls, node: Any, list_depth: int = 0, inline_context: bool = False
    ) -> str:
        """Recursively render a single parsed DOM node into Markdown."""
        if isinstance(node, str):
            return node.replace("\r\n", "\n")

        inline_hit = cls._renderInlineTag(node)
        if inline_hit is not None:
            return inline_hit

        tag = node["tag"]
        children = node["children"]
        if tag in cls.HEADING_LEVELS:
            lvl = cls.HEADING_LEVELS[tag]
            title = cls._renderInlineChildren(children)
            return f"\n\n{'#' * lvl} {title}\n\n" if title else ""
        if tag == "p":
            txt = cls._renderInlineChildren(children)
            if not txt:
                return ""
            return txt if inline_context else f"\n\n{txt}\n\n"
        if tag == "pre":
            return cls._renderPre(node)
        if tag in ("ul", "ol"):
            return cls._renderList(
                node, list_depth=list_depth, ordered=(tag == "ol")
            )
        if tag == "table":
            return cls._renderTable(node)
        if tag == "blockquote":
            inner_parts = [
                cls._renderNode(c, list_depth=list_depth, inline_context=False)
                for c in children
            ]
            inner_md = cls.EXCESS_BLANK_RE.sub(
                "\n\n", "".join(inner_parts)
            ).strip()
            if not inner_md:
                return ""
            quoted = "\n".join(
                (f"> {ln}" if ln.strip() else ">")
                for ln in inner_md.split("\n")
            )
            return f"\n\n{quoted}\n\n"

        rendered_children = [
            cls._renderNode(
                c,
                list_depth=list_depth,
                inline_context=(inline_context or tag == "span"),
            )
            for c in children
        ]
        joined = "".join(rendered_children)
        if tag in ("div", "aside", "main") and not inline_context:
            stripped = joined.strip()
            return f"\n\n{stripped}\n\n" if stripped else ""
        return joined

    @classmethod
    def htmlToMd(cls, raw_html: str) -> str:
        """Convert a Takeout HTML fragment into normalized CommonMark/GFM."""
        if not raw_html or not raw_html.strip():
            return ""
        builder = _DomBuilder()
        builder.feed(raw_html)
        builder.close()

        rendered = cls._renderNode(
            builder.root, list_depth=0, inline_context=False
        )
        rendered = rendered.replace("\r\n", "\n")
        cleaned_lines = [ln.rstrip() for ln in rendered.split("\n")]
        normalized = "\n".join(cleaned_lines)
        return cls.EXCESS_BLANK_RE.sub("\n\n", normalized).strip()


for _hc_alias, _hc_target in (
    ("choose_code_fence", "chooseCodeFence"),
    ("format_inline_code", "formatInlineCode"),
    ("html_to_markdown", "htmlToMd"),
    ("_collect_plain_text", "_collectPlainText"),
    ("_render_inline_children", "_renderInlineChildren"),
    ("_render_pre", "_renderPre"),
    ("_render_list", "_renderList"),
    ("_collect_table_rows", "_collectTableRows"),
    ("_render_table", "_renderTable"),
    ("_render_node", "_renderNode"),
):
    setattr(HtmlConverter, _hc_alias, getattr(HtmlConverter, _hc_target))
