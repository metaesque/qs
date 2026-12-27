"""Zero-CWD CLI parser and subcommand runner for the QS Borg web portal."""

import argparse
import http.server
import json
import os
from pathlib import Path
import sys
from typing import Any, Mapping, Optional, Sequence

from .DataService import DataService
from mxy import qs  # Paths
from mxy.core import web as common_web  # BlobStoreAdapter
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import memory  # MemoryHarvester

_BlobStore = getattr(
    common_web.BlobStoreAdapter,
    "BlobStoreAdapter",
    common_web.BlobStoreAdapter,
)
_AtomicWriter = getattr(
    workspace.AtomicFileWriter,
    "AtomicFileWriter",
    workspace.AtomicFileWriter,
)


class WebCli:
    """Builds and executes qs_web.py serve, stage-bundle, and mint-token CLIs."""

    DEFAULT_PORT = 7704

    @classmethod
    def defaultPort(
        cls,
        environ: Optional[Mapping[str, str]] = None,
        fallback: int = DEFAULT_PORT,
    ) -> int:
        """Return valid PORT env override in 1..65535 or fallback 7704."""
        env = os.environ if environ is None else environ
        raw = str(env.get("PORT") or "").strip()
        if raw.isdigit():
            parsed = int(raw)
            if 1 <= parsed <= 65535:
                return parsed
        return int(fallback)

    @classmethod
    def buildParser(
        cls, default_port: Optional[int] = None
    ) -> argparse.ArgumentParser:
        """Build zero-CWD CLI parser for serve, stage-bundle, and mint-token."""
        eff_port = (
            cls.defaultPort() if default_port is None else int(default_port)
        )
        parser = argparse.ArgumentParser(
            description="Zero-CWD CLI for the MetaClaw QS Story Weaver and Borg Web Portal."
        )
        parser.add_argument("--projects-root", default=None, metavar="PATH")
        sub = parser.add_subparsers(dest="subcommand")

        p_srv = sub.add_parser(
            "serve", help="Stage artifacts and start local QS Borg web server."
        )
        p_srv.add_argument("--host", default="127.0.0.1")
        p_srv.add_argument("--port", type=int, default=eff_port)
        p_srv.add_argument("--root-email", default="operator@example.com")
        p_srv.add_argument("--secret-key", default=None)
        p_srv.add_argument("--print-root-token", action="store_true")
        p_srv.add_argument(
            "--local-root",
            action="store_true",
            help="Auto-authenticate loopback 127.0.0.1/localhost requests as root.",
        )
        p_srv.add_argument("--dry-run", action="store_true")

        p_stg = sub.add_parser(
            "stage-bundle", help="Compile and stage role-scoped portal bundle."
        )
        p_stg.add_argument("--harvest", action="store_true")
        p_stg.add_argument("-o", "--output", default=None, metavar="DIR")
        p_stg.add_argument("--json", action="store_true", dest="as_json")

        p_tok = sub.add_parser(
            "mint-token", help="Mint a local session or preview token."
        )
        p_tok.add_argument("--email", default="operator@example.com")
        p_tok.add_argument(
            "--role",
            action="append",
            dest="roles",
            choices=("public", "family", "advisor", "root"),
            default=None,
        )
        p_tok.add_argument("--preview", action="store_true")
        p_tok.add_argument("--ttl-sec", type=int, default=86400)
        p_tok.add_argument("--secret-key", default=None)
        p_tok.add_argument("-o", "--output", default=None, metavar="PATH")
        return parser

    @staticmethod
    def createHttpServer(
        qs_srv: Any,
        host: str = "127.0.0.1",
        port: int = DEFAULT_PORT,
        bind_and_activate: bool = True,
    ) -> http.server.ThreadingHTTPServer:
        """Create a ThreadingHTTPServer bound to qs_srv.dispatch."""

        class _QsHandler(http.server.BaseHTTPRequestHandler):
            def _serve(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw_body = self.rfile.read(length) if length > 0 else b""
                peer = (
                    str(self.client_address[0]) if self.client_address else ""
                )
                st, hdrs, chunks = qs_srv.dispatch(
                    self.command,
                    self.path,
                    dict(self.headers.items()),
                    raw_body,
                    client_host=peer,
                )
                self.send_response(st)
                for h_k, h_v in hdrs.items():
                    self.send_header(h_k, h_v)
                self.end_headers()
                for chunk in chunks:
                    if chunk:
                        self.wfile.write(chunk)

            def do_GET(self) -> None:
                self._serve()

            def do_HEAD(self) -> None:
                self._serve()

            def do_POST(self) -> None:
                self._serve()

            def do_OPTIONS(self) -> None:
                self._serve()

            def log_message(self, _fmt: str, *_args: Any) -> None:
                return

        return http.server.ThreadingHTTPServer(
            (host, int(port)), _QsHandler, bind_and_activate=bind_and_activate
        )

    @classmethod
    def _runStage(
        cls, paths: Any, args: argparse.Namespace, server_cls: Any
    ) -> int:
        """Execute stage-bundle CLI workflow and emit Output path receipt."""
        bundle_dir = (
            Path(args.output).expanduser().resolve()
            if args.output
            else paths.portalBundleDir()
        )
        srv = server_cls(paths=paths, blob_store=_BlobStore(bundle_dir))
        if args.harvest:
            memory.MemoryHarvester(
                paths=paths, store=srv.data_service.memory_store
            ).harvestCorpus()
            srv.data_service.twin_compiler.compileAll(harvest_first=False)
        stage_res = srv.data_service.stageArtifacts(compile_missing=True)
        cat_rel = paths.lexicalRel(bundle_dir / DataService.CATALOG_BLOB_KEY)
        if args.as_json:
            print(
                json.dumps(
                    {**stage_res, "catalog_rel_path": cat_rel}, indent=2
                )
            )
            return 0
        print(
            f"[QS-WEB STAGE] Staged={stage_res['staged_count']} artifacts -> {cat_rel}"
        )
        print(f"  Output: {cat_rel}")
        return 0

    @classmethod
    def _runMint(
        cls, paths: Any, args: argparse.Namespace, server_cls: Any
    ) -> int:
        """Execute mint-token CLI workflow and emit optional file receipt."""
        roles = tuple(args.roles or ("root",))
        srv = server_cls(
            paths=paths,
            root_emails=(args.email,),
            secret_key=args.secret_key,
        )
        tok = srv.issueToken(
            sub=args.email,
            roles=roles,
            ttl_sec=args.ttl_sec,
            preview=bool(args.preview),
        )
        if args.output:
            out_p = Path(args.output).expanduser().resolve()
            _AtomicWriter.write_text_atomic(out_p, tok + "\n")
            print(f"  Output: {paths.lexicalRel(out_p)}")
        else:
            print(tok)
        return 0

    @classmethod
    def _runServe(
        cls, paths: Any, args: argparse.Namespace, server_cls: Any
    ) -> int:
        """Execute serve CLI workflow with fail-closed local-root checks."""
        try:
            srv = server_cls(
                paths=paths,
                root_emails=(args.root_email,),
                secret_key=args.secret_key,
                stage_on_init=True,
                local_root=bool(args.local_root),
                bind_host=args.host,
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

        cat_rel = paths.lexicalRel(
            paths.portalBundleDir() / DataService.CATALOG_BLOB_KEY
        )
        base_url = f"http://{args.host}:{args.port}"
        print(
            f"[QS-WEB SERVE] Listening on {base_url} (version {server_cls.VERSION})"
        )
        print(f"  Output: {cat_rel}")
        if args.local_root:
            print(f"  Local Root URL: {base_url}/ (loopback auto-root active)")
        if args.print_root_token:
            tok = srv.issueToken(sub=args.root_email, roles=("root",))
            print(f"  Root URL: {base_url}/?session_token={tok}")
        if args.dry_run:
            return 0
        httpd = srv.createHttpServer(host=args.host, port=args.port)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            httpd.server_close()
        return 0

    @classmethod
    def runCli(
        cls,
        argv: Optional[Sequence[str]] = None,
        server_cls: Optional[Any] = None,
    ) -> int:
        """Execute zero-CWD qs_web CLI subcommand and emit receipts."""
        if server_cls is None:
            from .WebServer import WebServer

            eff_cls: Any = WebServer
        else:
            eff_cls = server_cls
        parser = cls.buildParser(
            default_port=cls.defaultPort(fallback=eff_cls.DEFAULT_PORT)
        )
        args = parser.parse_args(argv)
        if not args.subcommand:
            parser.print_help()
            return 0

        paths = qs.Paths(projectsRoot=args.projects_root)
        if args.subcommand == "stage-bundle":
            return cls._runStage(paths, args, eff_cls)
        if args.subcommand == "mint-token":
            return cls._runMint(paths, args, eff_cls)
        return cls._runServe(paths, args, eff_cls)


for _c_alias, _c_target in (
    ("resolve_default_port", "defaultPort"),
    ("build_parser", "buildParser"),
    ("run_cli", "runCli"),
):
    setattr(WebCli, _c_alias, getattr(WebCli, _c_target))
