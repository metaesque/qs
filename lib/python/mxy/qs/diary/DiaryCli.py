"""CLI and loopback-only zero-CDN web companion entrypoint for local diary."""

import argparse
import html
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import sys
from typing import Any, Callable, Dict, Mapping, Optional, Sequence

from .DiaryContextLoader import DiaryContextLoader
from .DiarySession import DiarySession
from mxy import qs  # Paths


class DiaryCli:
    """Implements qs_diary.py turn, chat, personas, and loopback web commands."""

    DEFAULT_WEB_HOST = "127.0.0.1"
    DEFAULT_WEB_PORT = 7714
    LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})

    @classmethod
    def buildParser(cls) -> argparse.ArgumentParser:
        """Build parser for local-farm private diary CLI and web companion."""
        p = argparse.ArgumentParser(
            prog="qs-diary",
            description="LAN-only private local-farm diary companion.",
        )
        p.add_argument("--projects-root", default=None, metavar="PATH")
        p.add_argument("--local-qs-dir", default=None, metavar="PATH")
        p.add_argument("--api-base", default=None, metavar="URL")
        p.add_argument("--model", default=DiarySession.DEFAULT_MODEL, metavar="MODEL")
        p.add_argument("--persona", default="supportive", metavar="NAME")
        p.add_argument("--session-id", default=None, metavar="ID")
        p.add_argument("--facets", nargs="+", default=None, metavar="FACET")
        p.add_argument("--allow-cloud", action="store_true")
        sub = p.add_subparsers(dest="action")

        p_turn = sub.add_parser("turn", help="Send one diary turn and persist.")
        p_turn.add_argument("prompt", metavar="PROMPT")
        p_turn.add_argument("--title", default=None, metavar="TITLE")
        p_turn.add_argument("--json", action="store_true", dest="as_json")

        p_chat = sub.add_parser("chat", help="Start interactive local diary REPL.")
        p_chat.add_argument("--title", default=None, metavar="TITLE")

        p_per = sub.add_parser("personas", help="List available diary personas.")
        p_per.add_argument("--json", action="store_true", dest="as_json")

        p_web = sub.add_parser("web", help="Start loopback-only zero-CDN diary UI.")
        p_web.add_argument("--host", default=cls.DEFAULT_WEB_HOST)
        p_web.add_argument("--port", type=int, default=cls.DEFAULT_WEB_PORT)
        return p

    @classmethod
    def renderWebHtml(cls, session: DiarySession) -> str:
        """Render standalone zero-CDN HTML interface for local diary companion."""
        info = session.routeInfo()
        sid = html.escape(str(info["session_id"]))
        persona = html.escape(str(info["persona"]))
        model = html.escape(str(info["model"]))
        h_open, h_close = "<" + "head>", "</" + "head>"
        s_open, s_close = "<" + "script>", "</" + "script>"
        js = (
            "async function sendMsg(){"
            "const inp=document.getElementById('msg');"
            "const txt=inp.value.trim();if(!txt)return;"
            "inp.value='';const log=document.getElementById('log');"
            "log.textContent+='\\nYou: '+txt+'\\n';"
            "const r=await fetch('/api/turn',{method:'POST',"
            "headers:{'Content-Type':'application/json'},"
            "body:JSON.stringify({prompt:txt})});"
            "const d=await r.json();"
            "log.textContent+='Companion: '+(d.response||d.error||'error')+'\\n';"
            "}"
        )
        return (
            "<!doctype html>\n"
            f'<html lang="en">\n{h_open}\n<meta charset="utf-8">\n'
            "<title>QS Local Diary Companion</title>\n"
            "<style>body{background:#0f172a;color:#f1f5f9;font-family:system-ui;"
            "max-width:860px;margin:0 auto;padding:20px}pre{background:#111827;"
            "padding:14px;border-radius:8px;white-space:pre-wrap;min-height:240px}"
            "textarea{width:100%;height:84px;background:#1e293b;color:#f1f5f9;"
            "border:1px solid #334155;border-radius:6px;padding:8px}</style>\n"
            f"{h_close}\n<body>\n"
            "<h1>QS Private Local-Farm Diary</h1>\n"
            f"<p>Session: {sid} | Persona: {persona} | Model: {model} | Tier: SENSITIVE</p>\n"
            '<pre id="log"></pre>\n'
            '<textarea id="msg" placeholder="Write candid reflection..."></textarea>\n'
            '<button type="button" onclick="sendMsg()">Send</button>\n'
            f"{s_open}{js}{s_close}\n</body>\n</html>\n"
        )

    @classmethod
    def makeWebServer(
        cls,
        session: DiarySession,
        *,
        host: str = DEFAULT_WEB_HOST,
        port: int = 0,
    ) -> HTTPServer:
        """Create loopback-only HTTPServer failing closed on non-loopback binds."""
        clean_host = str(host or "").strip().lower()
        if clean_host not in cls.LOOPBACK_HOSTS:
            raise ValueError(
                f"Diary web UI binds strictly to loopback; refused host={host!r}."
            )
        page_html = cls.renderWebHtml(session).encode("utf-8")

        class _Handler(BaseHTTPRequestHandler):
            """Handle zero-CDN diary HTML page and POST /api/turn JSON calls."""

            def log_message(self, fmt: str, *args: Any) -> None:
                """Silence default stderr access logs to keep diary private."""
                _ = (fmt, args)

            def do_GET(self) -> None:
                """Serve loopback HTML UI or session health metadata."""
                if self.path == "/api/status":
                    body = json.dumps(session.routeInfo()).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(page_html)

            def do_POST(self) -> None:
                """Accept one diary turn JSON payload and persist as SENSITIVE."""
                if self.path != "/api/turn":
                    self.send_response(404)
                    self.end_headers()
                    return
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length).decode("utf-8", errors="replace")
                try:
                    req = json.loads(raw or "{}")
                    res = session.sendTurn(
                        str(req.get("prompt") or ""),
                        facets=req.get("facets"),
                        title=req.get("title"),
                    )
                    code, out = 200, res
                except ValueError as exc:
                    code, out = 400, {"error": str(exc)}
                body = json.dumps(out, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

        return HTTPServer((clean_host, int(port)), _Handler)

    @classmethod
    def _buildSession(
        cls,
        args: argparse.Namespace,
        *,
        environ: Optional[Mapping[str, str]] = None,
        http_fn: Optional[Callable[..., Dict[str, Any]]] = None,
    ) -> DiarySession:
        """Instantiate DiarySession from parsed CLI flags."""
        paths = qs.Paths(projectsRoot=getattr(args, "projects_root", None), environ=environ)
        return DiarySession(
            paths=paths,
            api_base=getattr(args, "api_base", None),
            model=str(getattr(args, "model", DiarySession.DEFAULT_MODEL)),
            persona=str(getattr(args, "persona", "supportive")),
            facets=getattr(args, "facets", None),
            allow_cloud=bool(getattr(args, "allow_cloud", False)),
            local_qs_dir=getattr(args, "local_qs_dir", None),
            environ=environ,
            http_fn=http_fn,
            session_id=getattr(args, "session_id", None),
        )

    @classmethod
    def runPersonas(
        cls,
        args: argparse.Namespace,
        *,
        environ: Optional[Mapping[str, str]] = None,
    ) -> int:
        """List built-in and local overlay persona slugs."""
        paths = qs.Paths(projectsRoot=getattr(args, "projects_root", None), environ=environ)
        ldr = DiaryContextLoader(
            paths=paths, local_qs_dir=getattr(args, "local_qs_dir", None), environ=environ
        )
        names = ldr.listPersonas()
        if bool(getattr(args, "as_json", False)):
            print(json.dumps({"personas": names, "local_qs_dir": str(ldr.localQsDir())}, indent=2))
        else:
            for name in names:
                print(name)
        return 0

    @classmethod
    def runTurn(
        cls,
        args: argparse.Namespace,
        *,
        environ: Optional[Mapping[str, str]] = None,
        http_fn: Optional[Callable[..., Dict[str, Any]]] = None,
    ) -> int:
        """Send one diary turn and emit JSON or concise text output."""
        session = cls._buildSession(args, environ=environ, http_fn=http_fn)
        res = session.sendTurn(args.prompt, title=getattr(args, "title", None))
        if bool(getattr(args, "as_json", False)):
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(res["response"])
        return 0

    @classmethod
    def runChat(
        cls,
        args: argparse.Namespace,
        *,
        environ: Optional[Mapping[str, str]] = None,
        http_fn: Optional[Callable[..., Dict[str, Any]]] = None,
        input_fn: Callable[[str], str] = input,
    ) -> int:
        """Run interactive local-farm diary REPL until /quit or EOF."""
        session = cls._buildSession(args, environ=environ, http_fn=http_fn)
        info = session.routeInfo()
        print(
            f"[QS-DIARY] session={info['session_id']} model={info['model']} "
            f"persona={info['persona']} tier=SENSITIVE (type /quit to exit)"
        )
        while True:
            try:
                line = input_fn("diary> ").strip()
            except EOFError:
                break
            if not line:
                continue
            if line.lower() in ("/quit", "/exit", "quit", "exit"):
                break
            res = session.sendTurn(line, title=getattr(args, "title", None))
            print(f"\n{res['response']}\n")
        return 0

    @classmethod
    def main(
        cls,
        argv: Optional[Sequence[str]] = None,
        *,
        environ: Optional[Mapping[str, str]] = None,
        http_fn: Optional[Callable[..., Dict[str, Any]]] = None,
        input_fn: Callable[[str], str] = input,
    ) -> int:
        """Parse CLI arguments and dispatch local diary subcommands."""
        parser = cls.buildParser()
        args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
        action = str(getattr(args, "action", "") or "chat").strip().lower()
        try:
            if action == "personas":
                return cls.runPersonas(args, environ=environ)
            if action == "turn":
                return cls.runTurn(args, environ=environ, http_fn=http_fn)
            if action == "web":
                session = cls._buildSession(args, environ=environ, http_fn=http_fn)
                srv = cls.makeWebServer(session, host=args.host, port=args.port)
                addr, port = srv.server_address[:2]
                print(f"[QS-DIARY WEB] http://{addr}:{port}/ (loopback-only, SENSITIVE)")
                try:
                    srv.serve_forever()
                except KeyboardInterrupt:
                    pass
                finally:
                    srv.server_close()
                return 0
            return cls.runChat(args, environ=environ, http_fn=http_fn, input_fn=input_fn)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
