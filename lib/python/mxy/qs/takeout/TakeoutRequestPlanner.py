"""Plans and launches authenticated Chrome /u/N Google Takeout requests."""

import base64
import io
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
import urllib.error
import urllib.parse
import urllib.request

from .ChromeAccountResolver import ChromeAccountResolver
from .TakeoutCatalog import TakeoutCatalog
from mxy import qs  # Paths


class TakeoutRequestPlanner:
    """Validates Takeout services, launches Chrome profiles, and drives DOM/CDP."""

    ENV_CHROME_BIN = "WMC_CHROME_BIN"
    MACOS_CHROME_BIN = (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    )
    LINUX_CHROME_BINS: Tuple[str, ...] = (
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
    )
    VALID_FORMATS: Tuple[str, ...] = ("tgz", "zip")
    VALID_SIZES_GB: Tuple[int, ...] = (1, 2, 4, 10, 50)

    def __init__(
        self,
        resolver: Optional[ChromeAccountResolver] = None,
        paths: Optional[Any] = None,
        popen_fn: Optional[Callable[..., Any]] = None,
        http_fn: Optional[Callable[[str, str, float], Any]] = None,
        ws_eval_fn: Optional[Callable[[str, str, float], Any]] = None,
        platform_name: Optional[str] = None,
        environ: Optional[Mapping[str, str]] = None,
    ) -> None:
        """Bind ChromeAccountResolver and injectable browser/CDP seams."""
        self._environ: Mapping[str, str] = (
            environ if environ is not None else os.environ
        )
        self.paths = (
            paths if paths is not None else qs.Paths(environ=self._environ)
        )
        self.resolver = (
            resolver
            if resolver is not None
            else ChromeAccountResolver(paths=self.paths, environ=self._environ)
        )
        self._popen_fn = popen_fn if popen_fn is not None else subprocess.Popen
        self._http_fn = http_fn if http_fn is not None else self._defaultHttpJson
        self._ws_eval_fn = (
            ws_eval_fn if ws_eval_fn is not None else self._wsEval
        )
        self._platform = str(platform_name or sys.platform).lower()

    @classmethod
    def _resolveSingleToken(cls, token: str) -> List[Dict[str, Any]]:
        """Resolve one tier keyword, preset, slug, or data-id token."""
        clean = str(token or "").strip()
        if not clean:
            return []
        low = clean.lower()
        up = clean.upper()
        if low in ("all", "*"):
            return TakeoutCatalog.allServices()
        if low == "active":
            return TakeoutCatalog.activeServices()
        if up in TakeoutCatalog.TIER_LABELS:
            return TakeoutCatalog.byTier(up)
        if low.startswith("tier:") and len(clean) == 6:
            return TakeoutCatalog.byTier(clean[5:].upper())
        if low.startswith("tiers:"):
            merged: List[Dict[str, Any]] = []
            for ch in clean[6:].replace("+", ""):
                if ch.strip():
                    merged.extend(TakeoutCatalog.byTier(ch.upper()))
            return merged
        return TakeoutCatalog.resolve(clean)

    @classmethod
    def parseServices(
        cls, specs: Sequence[str] | str
    ) -> List[Dict[str, Any]]:
        """Validate service slugs or tiers against TakeoutCatalog's 60 data-ids."""
        raw_items = [specs] if isinstance(specs, str) else list(specs or ())
        catalog_ids = {s["data_id"] for s in TakeoutCatalog.allServices()}
        resolved: List[Dict[str, Any]] = []
        seen: set[str] = set()
        unknown: List[str] = []

        for item in raw_items:
            for chunk in str(item or "").split(","):
                tok = chunk.strip()
                if not tok:
                    continue
                hits = cls._resolveSingleToken(tok)
                if not hits and " " in tok:
                    sub_hits: List[Dict[str, Any]] = []
                    sub_bad: List[str] = []
                    for sub in tok.split():
                        sh = cls._resolveSingleToken(sub)
                        if sh:
                            sub_hits.extend(sh)
                        else:
                            sub_bad.append(sub)
                    if not sub_bad:
                        hits = sub_hits
                if not hits:
                    unknown.append(tok)
                    continue
                for svc in hits:
                    did = str(svc["data_id"])
                    if did not in catalog_ids:
                        raise ValueError(f"Unregistered catalog data_id: {did!r}")
                    if did not in seen:
                        seen.add(did)
                        resolved.append(svc)

        if unknown:
            raise ValueError(
                f"Unknown Takeout service or tier: {', '.join(unknown)}."
            )
        if not resolved:
            raise ValueError("At least one Takeout service or tier is required.")
        return resolved

    @classmethod
    def validateOptions(
        cls, fmt: str = "tgz", max_size_gb: int = 50
    ) -> Tuple[str, int]:
        """Validate Takeout archive format (tgz|zip) and split size in GB."""
        clean_fmt = str(fmt or "tgz").strip().lower().lstrip(".")
        if clean_fmt == "tar.gz":
            clean_fmt = "tgz"
        if clean_fmt not in cls.VALID_FORMATS:
            raise ValueError(
                f"Invalid Takeout format {fmt!r}; expected tgz or zip."
            )
        try:
            size_val = int(max_size_gb)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"Invalid max_size_gb {max_size_gb!r}; expected integer."
            ) from exc
        if size_val not in cls.VALID_SIZES_GB:
            allowed = ", ".join(str(v) for v in cls.VALID_SIZES_GB)
            raise ValueError(
                f"Invalid max_size_gb {size_val}; expected one of {allowed}."
            )
        return clean_fmt, size_val

    @classmethod
    def buildSelectionJs(
        cls,
        data_ids: Sequence[str],
        fmt: str = "tgz",
        max_size_gb: int = 50,
    ) -> str:
        """Synthesize browser JS toggling Takeout checkboxes by data-id."""
        clean_fmt, size_val = cls.validateOptions(fmt=fmt, max_size_gb=max_size_gb)
        catalog_ids = {s["data_id"] for s in TakeoutCatalog.allServices()}
        ordered_ids: List[str] = []
        for raw_id in data_ids:
            did = str(raw_id or "").strip().lower()
            if not did or did not in catalog_ids:
                raise ValueError(f"Invalid Takeout data_id: {raw_id!r}")
            if did not in ordered_ids:
                ordered_ids.append(did)
        if not ordered_ids:
            raise ValueError("data_ids cannot be empty.")

        ids_json = json.dumps(ordered_ids)
        fmt_json = json.dumps(clean_fmt)
        return (
            "(function(){"
            f"var ids={ids_json},want=new Set(ids);"
            "var byId=new Map();"
            "Array.from(document.querySelectorAll('[data-id]')).forEach(function(el){"
            "var id=String(el.getAttribute('data-id')||'').trim();"
            "if(!id||byId.has(id))return;"
            "var cb=el.matches('input[type=\"checkbox\"]')?el:"
            "el.querySelector('input[type=\"checkbox\"],[role=\"checkbox\"]');"
            "if(cb)byId.set(id,cb);"
            "});"
            "var matched=[],checked=[],unchecked=0;"
            "byId.forEach(function(cb,id){"
            "var should=want.has(id);"
            "var isInp=cb.tagName==='INPUT';"
            "var cur=isInp?Boolean(cb.checked):cb.getAttribute('aria-checked')==='true';"
            "if(cur!==should){"
            "cb.click();"
            "var after=isInp?Boolean(cb.checked):cb.getAttribute('aria-checked')==='true';"
            "if(isInp&&after!==should){"
            "cb.checked=should;"
            "cb.dispatchEvent(new Event('input',{bubbles:true}));"
            "cb.dispatchEvent(new Event('change',{bubbles:true}));"
            "}"
            "}"
            "if(should){matched.push(id);checked.push(id);}else{unchecked+=1;}"
            "});"
            "var missing=ids.filter(function(id){return !byId.has(id);});"
            "var res={ok:missing.length===0&&matched.length!==0,"
            "requested:ids.length,matched:matched,checked:checked,"
            f"unchecked:unchecked,missing:missing,format:{fmt_json},max_size_gb:{size_val}}};"
            "console.info('[QS-TAKEOUT]',res);"
            "return res;"
            "})()"
        )

    @classmethod
    def buildBookmarklet(
        cls,
        data_ids: Sequence[str],
        fmt: str = "tgz",
        max_size_gb: int = 50,
    ) -> str:
        """Build a one-click javascript:void(...) Takeout checkbox bookmarklet."""
        expr = cls.buildSelectionJs(data_ids, fmt=fmt, max_size_gb=max_size_gb)
        encoded = urllib.parse.quote(f"void({expr});", safe="(),;:=!*'~-_.")
        return f"javascript:{encoded}"

    def _resolveChromeBinary(self) -> str:
        """Locate the Google Chrome executable path without consulting CWD."""
        env_bin = str(self._environ.get(self.ENV_CHROME_BIN) or "").strip()
        if env_bin:
            return env_bin
        if self._platform.startswith("darwin"):
            mac_p = Path(self.MACOS_CHROME_BIN)
            if mac_p.is_file():
                return str(mac_p)
        for cand in self.LINUX_CHROME_BINS:
            hit = shutil.which(cand)
            if hit:
                return hit
        if self._platform.startswith("darwin"):
            return self.MACOS_CHROME_BIN
        return "google-chrome"

    def chromeCommand(
        self,
        profile_dir: str,
        url: str,
        cdp_port: Optional[int] = None,
    ) -> List[str]:
        """Construct Chrome CLI argv targeting --profile-directory and url."""
        pdir = str(profile_dir or "").strip()
        target_url = str(url or "").strip()
        if not pdir or not target_url:
            raise ValueError("Both profile_dir and url are required.")
        cmd = [self._resolveChromeBinary(), f"--profile-directory={pdir}"]
        if cdp_port is not None:
            port = int(cdp_port)
            if port <= 0 or port > 65535:
                raise ValueError(f"Invalid cdp_port: {cdp_port!r}")
            cmd.append(f"--remote-debugging-port={port}")
        cmd.append(target_url)
        return cmd

    def planRequest(
        self,
        account: str,
        services: Sequence[str] | str,
        fmt: str = "tgz",
        max_size_gb: int = 50,
    ) -> Dict[str, Any]:
        """Resolve Chrome /u/N account binding and build Takeout request plan."""
        clean_fmt, size_val = self.validateOptions(fmt=fmt, max_size_gb=max_size_gb)
        acct = self.resolver.resolveEmail(account)
        resolved_svcs = self.parseServices(services)
        data_ids = [str(s["data_id"]) for s in resolved_svcs]
        js_code = self.buildSelectionJs(
            data_ids, fmt=clean_fmt, max_size_gb=size_val
        )
        bmark = self.buildBookmarklet(
            data_ids, fmt=clean_fmt, max_size_gb=size_val
        )
        cmd = self.chromeCommand(
            acct["profile_directory"], acct["takeout_url"]
        )
        compact_svcs = [
            {
                "data_id": s["data_id"],
                "name": s["name"],
                "stream": s["stream"],
                "tier": s["tier"],
                "folder": s["folder"],
            }
            for s in resolved_svcs
        ]
        return {
            "account": acct["email"],
            "profile_directory": acct["profile_directory"],
            "profile_display_name": acct["profile_display_name"],
            "authuser_slot": acct["authuser_slot"],
            "takeout_url": acct["takeout_url"],
            "source": acct.get("source", "chrome"),
            "format": clean_fmt,
            "max_size_gb": size_val,
            "service_count": len(compact_svcs),
            "data_ids": data_ids,
            "services": compact_svcs,
            "chrome_command": cmd,
            "selection_js": js_code,
            "bookmarklet": bmark,
        }

    def openBrowser(
        self,
        plan: Mapping[str, Any],
        cdp_port: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Launch authenticated Chrome --profile-directory at takeout_url."""
        cmd = self.chromeCommand(
            str(plan["profile_directory"]),
            str(plan["takeout_url"]),
            cdp_port=cdp_port,
        )
        proc = self._popen_fn(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return {
            "launched": True,
            "pid": getattr(proc, "pid", None),
            "command": cmd,
        }

    @staticmethod
    def _defaultHttpJson(url: str, method: str, timeout_sec: float) -> Any:
        """Execute a loopback CDP HTTP JSON request using urllib.request."""
        req = urllib.request.Request(url, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if method == "PUT" and exc.code == 405:
                req_get = urllib.request.Request(url, method="GET")
                with urllib.request.urlopen(req_get, timeout=timeout_sec) as r2:
                    return json.loads(r2.read().decode("utf-8"))
            raise

    @staticmethod
    def _wsSendText(sock: Any, payload_text: str) -> None:
        """Encode and transmit one RFC 6455 client-masked UTF-8 text frame."""
        data = payload_text.encode("utf-8")
        mask = os.urandom(4)
        n = len(data)
        header = bytearray([0x81])
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack(">H", n))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack(">Q", n))
        header.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
        sock.sendall(bytes(header) + masked)

    @staticmethod
    def _wsReadExact(sock: Any, buf: bytearray, count: int) -> bytes:
        """Read exactly count bytes from pre-buffered bytes plus socket."""
        while len(buf) < count:
            chunk = sock.recv(max(4096, count - len(buf)))
            if not chunk:
                raise RuntimeError("CDP WebSocket closed unexpectedly.")
            buf.extend(chunk)
        out = bytes(buf[:count])
        del buf[:count]
        return out

    @classmethod
    def _wsRecvFrame(cls, sock: Any, buf: bytearray) -> Tuple[int, bytes]:
        """Decode one RFC 6455 WebSocket frame from sock and pre-buffer."""
        head = cls._wsReadExact(sock, buf, 2)
        opcode = head[0] & 0x0F
        is_masked = bool(head[1] & 0x80)
        length = head[1] & 0x7F
        if length == 126:
            length = struct.unpack(">H", cls._wsReadExact(sock, buf, 2))[0]
        elif length == 127:
            length = struct.unpack(">Q", cls._wsReadExact(sock, buf, 8))[0]
        mask = cls._wsReadExact(sock, buf, 4) if is_masked else b""
        body = cls._wsReadExact(sock, buf, length)
        if is_masked:
            body = bytes(b ^ mask[i & 3] for i, b in enumerate(body))
        return opcode, body

    @classmethod
    def _wsEval(
        cls,
        ws_url: str,
        expression: str,
        timeout_sec: float = 5.0,
        sock_factory: Optional[Callable[..., Any]] = None,
    ) -> Any:
        """Evaluate JS expression over CDP WebSocket Runtime.evaluate."""
        parsed = urllib.parse.urlparse(ws_url)
        host = parsed.hostname or "127.0.0.1"
        port = int(parsed.port or 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        connect = (
            sock_factory
            if sock_factory is not None
            else socket.create_connection
        )
        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        req_lines = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {ws_key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        with connect((host, port), timeout=timeout_sec) as sock:
            sock.sendall(req_lines.encode("ascii"))
            buf = bytearray()
            while b"\r\n\r\n" not in buf:
                chunk = sock.recv(4096)
                if not chunk:
                    raise RuntimeError("Empty CDP WebSocket handshake.")
                buf.extend(chunk)
            sep_idx = buf.index(b"\r\n\r\n") + 4
            status_head = bytes(buf[:sep_idx]).decode("latin-1", errors="replace")
            del buf[:sep_idx]
            if " 101 " not in status_head.splitlines()[0]:
                raise RuntimeError(f"CDP WebSocket upgrade failed: {status_head.splitlines()[0]}")

            rpc = json.dumps(
                {
                    "id": 1,
                    "method": "Runtime.evaluate",
                    "params": {
                        "expression": expression,
                        "returnByValue": True,
                        "awaitPromise": True,
                    },
                }
            )
            cls._wsSendText(sock, rpc)
            for _ in range(64):
                opcode, body = cls._wsRecvFrame(sock, buf)
                if opcode == 0x8:
                    raise RuntimeError("CDP WebSocket closed before reply.")
                if opcode != 0x1:
                    continue
                msg = json.loads(body.decode("utf-8"))
                if msg.get("id") != 1:
                    continue
                if "error" in msg:
                    raise RuntimeError(f"CDP RPC error: {msg['error']}")
                res_obj = msg.get("result") or {}
                if "exceptionDetails" in res_obj:
                    raise RuntimeError(f"CDP JS exception: {res_obj['exceptionDetails']}")
                inner = res_obj.get("result") or {}
                return inner.get("value")
        raise RuntimeError("Timed out awaiting CDP Runtime.evaluate response.")

    def driveCdp(
        self,
        plan: Mapping[str, Any],
        cdp_port: int,
        timeout_sec: float = 5.0,
    ) -> Dict[str, Any]:
        """Drive Takeout DOM checkbox selection via Chrome DevTools Protocol."""
        port = int(cdp_port)
        if port <= 0 or port > 65535:
            raise ValueError(f"Invalid cdp_port: {cdp_port!r}")
        target_url = str(plan["takeout_url"])
        try:
            raw_list = self._http_fn(
                f"http://127.0.0.1:{port}/json/list", "GET", timeout_sec
            )
            pages = [
                t
                for t in (raw_list if isinstance(raw_list, list) else ())
                if isinstance(t, Mapping)
                and t.get("type") == "page"
                and t.get("webSocketDebuggerUrl")
            ]
            chosen = next(
                (t for t in pages if str(t.get("url") or "").startswith(target_url)),
                None,
            )
            if chosen is None:
                chosen = next(
                    (
                        t
                        for t in pages
                        if "takeout.google.com" in str(t.get("url") or "")
                    ),
                    None,
                )
            if chosen is None:
                enc = urllib.parse.quote(target_url, safe=":/?&=%")
                opened = self._http_fn(
                    f"http://127.0.0.1:{port}/json/new?{enc}",
                    "PUT",
                    timeout_sec,
                )
                if isinstance(opened, Mapping) and opened.get("webSocketDebuggerUrl"):
                    chosen = opened
            if chosen is None:
                raise RuntimeError("No debuggable Takeout tab available on CDP.")
            ws_url = str(chosen["webSocketDebuggerUrl"])
            val = self._ws_eval_fn(
                ws_url, str(plan["selection_js"]), timeout_sec
            )
            return {
                "ok": True,
                "mode": "cdp",
                "cdp_port": port,
                "target_url": str(chosen.get("url") or target_url),
                "selection": val,
            }
        except (OSError, ValueError, RuntimeError) as exc:
            return {
                "ok": False,
                "mode": "fallback",
                "cdp_port": port,
                "error": str(exc),
            }

    def executeRequest(
        self,
        account: str,
        services: Sequence[str] | str,
        fmt: str = "tgz",
        max_size_gb: int = 50,
        open_browser: bool = False,
        cdp_port: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Plan Takeout request and optionally launch Chrome and/or drive CDP."""
        plan = self.planRequest(
            account=account,
            services=services,
            fmt=fmt,
            max_size_gb=max_size_gb,
        )
        launch: Optional[Dict[str, Any]] = None
        if open_browser:
            launch = self.openBrowser(plan, cdp_port=cdp_port)
        if cdp_port is not None:
            automation = self.driveCdp(plan, cdp_port=int(cdp_port))
        else:
            automation = {
                "ok": False,
                "mode": "fallback",
                "reason": "cdp_disabled",
            }
        out = dict(plan)
        out["launch"] = launch
        out["automation"] = automation
        return out

    @classmethod
    def formatReport(
        cls,
        result: Mapping[str, Any],
        include_js: bool = True,
        include_bookmarklet: bool = True,
    ) -> str:
        """Render plain-text Takeout request summary and JS/bookmarklet steps."""
        ids_csv = ", ".join(str(d) for d in (result.get("data_ids") or ()))
        lines = [
            f"[TAKEOUT-REQUEST] Account={result['account']} | "
            f"Profile={result['profile_directory']} ({result['profile_display_name']}) | "
            f"Slot=/u/{result['authuser_slot']}",
            f"  Takeout URL : {result['takeout_url']}",
            f"  Delivery    : format=.{result['format']} | max_size={result['max_size_gb']} GB | "
            f"services={result['service_count']}",
            f"  Data IDs    : {ids_csv}",
        ]
        launch = result.get("launch")
        if isinstance(launch, Mapping) and launch.get("launched"):
            lines.append("  Browser     : launched authenticated Chrome profile")
        auto = result.get("automation") or {}
        if isinstance(auto, Mapping) and auto.get("ok"):
            sel = auto.get("selection") or {}
            chk = len(sel.get("checked") or ()) if isinstance(sel, Mapping) else 0
            lines.append(
                f"  CDP Status  : checked {chk} service(s) on port {auto.get('cdp_port')}"
            )
            return "\n".join(lines)
        if isinstance(auto, Mapping) and auto.get("error"):
            lines.append(f"  CDP Fallback: {auto['error']}")
        if include_js:
            lines.append("")
            lines.append("DevTools Console Snippet (paste on Takeout page):")
            lines.append(str(result["selection_js"]))
        if include_bookmarklet:
            lines.append("")
            lines.append("One-Click Bookmarklet URL:")
            lines.append(str(result["bookmarklet"]))
        return "\n".join(lines)
