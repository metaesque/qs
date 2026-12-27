#!/usr/bin/env python3
"""Unit tests for mxy.qs.web.WebServer and QsWebServer shim."""

import importlib
import json
from pathlib import Path
import sys
import tempfile
from typing import Any, Dict, Mapping, Optional, Tuple
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import web  # noqa: E402  # WebServer
from mxy.qs.takeout.gemini import model, store  # noqa: E402  # Chat, Prompt, Response, Turn, IntermediaryStore


class TestWebServer(unittest.TestCase):
    """Verify WebServer loopback auth, /api/quota/chats, and inspect costs."""

    SECRET = "unit_test_web_secret_0123456789abcdef"

    @classmethod
    def _makeServer(
        cls, tmp: str, local_root: bool = False
    ) -> web.WebServer:
        """Create isolated WebServer in a resolved temporary workspace."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests", "web"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        (root / "qs" / "web" / "index.html").write_text(
            "<!doctype html><title>QS Portal</title>", encoding="utf-8"
        )
        paths = qs.Paths(projectsRoot=root, environ={})
        srv = web.WebServer(
            paths=paths,
            secret_key=cls.SECRET,
            root_emails=("operator@example.com",),
            clock_fn=lambda: 1796580000.0,
            stage_on_init=True,
            local_root=local_root,
            environ={},
        )
        srv.policy.bind_user("todd@hq.example.com", ("family",))
        return srv

    @staticmethod
    def _callJson(
        srv: web.WebServer,
        method: str,
        target: str,
        token: Optional[str] = None,
        body_obj: Optional[Mapping[str, Any]] = None,
        extra_headers: Optional[Mapping[str, str]] = None,
        client_host: str = "127.0.0.1",
    ) -> Tuple[int, Dict[str, Any]]:
        """Dispatch HTTP request to srv and decode UTF-8 JSON body."""
        hdrs: Dict[str, str] = dict(extra_headers or {})
        if token:
            hdrs["Authorization"] = f"Bearer {token}"
        raw_body = (
            json.dumps(body_obj).encode("utf-8") if body_obj is not None else b""
        )
        st, _rh, chunks = srv.dispatch(
            method,
            target,
            headers=hdrs,
            body=raw_body,
            client_host=client_host,
        )
        data = b"".join(chunks).decode("utf-8")
        return st, (json.loads(data) if data.strip() else {})

    def test_validateLocalBind(self) -> None:
        """Verify validateLocalBind guards and defaultPolicy RBAC scopes."""
        self.assertEqual(
            web.WebServer.validateLocalBind("127.0.0.1", {}), "127.0.0.1"
        )
        with self.assertRaises(ValueError):
            web.WebServer.validateLocalBind("0.0.0.0", {})
        with self.assertRaises(ValueError):
            web.WebServer.validateLocalBind(
                "127.0.0.1", {"K_SERVICE": "qs-portal"}
            )
        pol = web.WebServer.defaultPolicy(("operator@example.com",))
        expanded = pol.expand_roles(("root",))
        r_scopes, w_scopes = pol.effective_scopes(expanded)
        self.assertIn("root", expanded)
        self.assertIn("*", r_scopes)
        self.assertIn("*", w_scopes)
        self.assertTrue(pol.can_read(expanded, "family"))
        self.assertFalse(
            pol.can_read(pol.expand_roles(("public",)), "family")
        )

    def test_issueToken(self) -> None:
        """Verify issueToken and fail-closed local_root authRequest guards."""
        with tempfile.TemporaryDirectory() as tmp:
            srv = self._makeServer(tmp, local_root=True)
            local_p = srv.authRequest(headers={"Host": "127.0.0.1:7704"})
            self.assertEqual(local_p["auth_method"], "local_root")
            self.assertIn("root", local_p["roles"])

            proxied_p = srv.authRequest(
                headers={"X-Forwarded-For": "203.0.113.10"}
            )
            self.assertFalse(proxied_p["authenticated"])

            rebind_p = srv.authRequest(headers={"Host": "evil.example.org"})
            self.assertFalse(rebind_p["authenticated"])

            fam_tok = srv.issueToken("todd@hq.example.com", roles=("family",))
            fam_p = srv.authRequest(
                headers={"Authorization": f"Bearer {fam_tok}"}
            )
            self.assertEqual(fam_p["roles"], ["family", "public"])

    def test_dispatch_memories(self) -> None:
        """Verify dispatch across whoami, memories CRUD, and RBAC twin views."""
        with tempfile.TemporaryDirectory() as tmp:
            srv = self._makeServer(tmp)
            root_tok = srv.issueToken("operator@example.com", roles=("root",))
            fam_tok = srv.issueToken("todd@hq.example.com", roles=("family",))

            st_w, who = self._callJson(
                srv, "GET", "/api/auth/whoami", token=root_tok
            )
            self.assertEqual(st_w, 200)
            self.assertTrue(who["is_root"])

            st_den, _ = self._callJson(
                srv,
                "POST",
                "/api/memories",
                token=fam_tok,
                body_obj={"slug": "x", "summary": "Denied."},
            )
            self.assertEqual(st_den, 403)

            st_up, up_res = self._callJson(
                srv,
                "POST",
                "/api/memories",
                token=root_tok,
                body_obj={
                    "kind": "MEM",
                    "scope": "user",
                    "category": "notation",
                    "slug": "fam_note",
                    "summary": "Family shared notation.",
                    "privacy_tier": "family",
                },
            )
            self.assertEqual(st_up, 200)
            self.assertTrue(up_res["ok"])

            st_q, q_fam = self._callJson(
                srv, "GET", "/api/memories", token=fam_tok
            )
            self.assertEqual(st_q, 200)
            self.assertEqual(q_fam["count"], 1)

            st_t, twin = self._callJson(
                srv, "GET", "/api/twin?tier=family", token=fam_tok
            )
            self.assertEqual(st_t, 200)
            self.assertEqual(twin["tier"], "family")

            st_priv, _ = self._callJson(
                srv, "GET", "/api/twin?tier=private", token=fam_tok
            )
            self.assertEqual(st_priv, 403)

    def test_dispatch_chats(self) -> None:
        """Verify /api/chats/* cost fields, /api/quota/chats, and /actionz."""
        with tempfile.TemporaryDirectory() as tmp:
            srv = self._makeServer(tmp)
            istore = store.IntermediaryStore(srv.paths, "wade")
            t1 = model.Turn(
                chat_id="srvchat1",
                timestamp_iso="2026-12-06T15:00:00Z",
                timestamp_utc="2026-12-06T15:00:00Z",
                timestamp_epoch=1796569200.0,
                date_ymd="2026-12-06",
                prompt=model.Prompt(
                    "[HIGH]\nCheck Kodiak solar shunt wiring.", token_count=25_000,
                    token_count_source="rust_tokenizer"
                ),
                response=model.Response(
                    "Battery Minus and Load Minus verified.", token_count=3_000,
                    token_count_source="rust_tokenizer"
                ),
                turn_index=1,
                prompt_tokens=25_000,
                response_tokens=3_000,
                total_tokens=28_000,
                token_count_source="rust_tokenizer",
            )
            t2 = model.Turn(
                chat_id="srvchat1",
                timestamp_iso="2026-12-06T15:04:00Z",
                timestamp_utc="2026-12-06T15:04:00Z",
                timestamp_epoch=1796569440.0,
                date_ymd="2026-12-06",
                prompt=model.Prompt(
                    "[MED]\nVerify 24V LiFePO4 solar array input.", token_count=8_000,
                    token_count_source="rust_tokenizer"
                ),
                response=model.Response(
                    "Array charge curve verified.", token_count=2_000,
                    token_count_source="rust_tokenizer"
                ),
                turn_index=2,
                prompt_tokens=8_000,
                response_tokens=2_000,
                total_tokens=10_000,
                token_count_source="rust_tokenizer",
            )
            istore.upsertChats(
                [model.Chat(chat_id="srvchat1", account="wade", turns=[t1, t2])]
            )

            root_tok = srv.issueToken("operator@example.com", roles=("root",))
            fam_tok = srv.issueToken("todd@hq.example.com", roles=("family",))

            st_den, _ = self._callJson(srv, "GET", "/api/quota/chats", token=fam_tok)
            self.assertEqual(st_den, 403)

            st_ov, ov = self._callJson(srv, "GET", "/api/chats/overview", token=root_tok)
            self.assertEqual(st_ov, 200)
            self.assertEqual(ov["totals"]["chat_count"], 1)
            self.assertIn("cost_summary", ov)
            self.assertGreater(
                ov["recent_chats"][0]["kv_cached_calibrated_usd"], 0.0
            )

            st_ins, ins = self._callJson(
                srv, "GET", "/api/chats/srvchat1/inspect", token=root_tok
            )
            self.assertEqual(st_ins, 200)
            self.assertEqual(ins["total_turns"], 2)
            self.assertIn("cost_summary", ins)
            self.assertIsNotNone(ins["turns"][1]["cost"])
            self.assertLess(
                ins["turns"][1]["cost"]["kv_cached_calibrated_usd"],
                ins["turns"][1]["cost"]["uncached_calibrated_usd"],
            )

            st_qc, qc = self._callJson(
                srv, "GET", "/api/quota/chats?days=14&top_chats=5", token=root_tok
            )
            self.assertEqual(st_qc, 200)
            self.assertTrue(qc["by_chat"])
            self.assertEqual(len(qc["chat_rollups"]), 1)

            st_qs, q_single = self._callJson(
                srv, "GET", "/api/quota/chats?chat=srvchat1", token=root_tok
            )
            self.assertEqual(st_qs, 200)
            self.assertEqual(q_single["mode"], "single_chat")
            self.assertEqual(len(q_single["selected_chats"][0]["turns"]), 2)

            st_srch, srch = self._callJson(
                srv, "GET", "/api/chats/search?q=Kodiak", token=root_tok
            )
            self.assertEqual(st_srch, 200)
            self.assertGreaterEqual(len(srch["matches"]), 1)

            st_qt, qt = self._callJson(
                srv, "GET", "/api/quota?days=7", token=root_tok
            )
            self.assertEqual(st_qt, 200)
            self.assertIn("summary_cards", qt)

            st_act, act = self._callJson(
                srv,
                "POST",
                "/actionz/compile_twin",
                token=root_tok,
                body_obj={"params": {"tier": "public"}},
            )
            self.assertEqual(st_act, 200)
            self.assertTrue(act["ok"])

    @staticmethod
    def _seedGraphChat(srv: web.WebServer) -> None:
        """Seed one Carbon turn into IntermediaryStore for /quota-graphs tests."""
        istore = store.IntermediaryStore(srv.paths, "wade")
        t1 = model.Turn(
            chat_id="graphchat1",
            timestamp_iso="2026-12-06T16:00:00Z",
            timestamp_utc="2026-12-06T16:00:00Z",
            timestamp_epoch=1796572800.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt(
                "[HIGH]\nPlot SVG cost timeline.",
                token_count=30_000,
                token_count_source="rust_tokenizer",
            ),
            response=model.Response(
                "Rendered dual-axis SVG.",
                token_count=2_500,
                token_count_source="rust_tokenizer",
            ),
            turn_index=1,
            prompt_tokens=30_000,
            response_tokens=2_500,
            total_tokens=32_500,
            token_count_source="rust_tokenizer",
            model_slug="gemini-4-carbon",
        )
        istore.upsertChats(
            [
                model.Chat(
                    chat_id="graphchat1",
                    account="wade",
                    title="qs: portal graph route",
                    turns=[t1],
                )
            ]
        )

    def test_dispatch_graphs(self) -> None:
        """Verify GET/HEAD /quota-graphs RBAC, query tokens, and 400 guards."""
        with tempfile.TemporaryDirectory() as tmp:
            srv = self._makeServer(tmp)
            self._seedGraphChat(srv)
            root_tok = srv.issueToken("operator@example.com", roles=("root",))
            fam_tok = srv.issueToken("todd@hq.example.com", roles=("family",))

            self.assertEqual(self._callJson(srv, "GET", "/quota-graphs")[0], 401)
            self.assertEqual(
                self._callJson(srv, "GET", "/quota-graphs?token=bad.jwt.sig")[0],
                401,
            )
            self.assertEqual(
                self._callJson(srv, "GET", "/quota-graphs", token=fam_tok)[0],
                403,
            )

            for q_key in ("token", "session_token"):
                st_ok, hdrs, chunks = srv.dispatch(
                    "GET",
                    f"/quota-graphs?days=14&{q_key}={root_tok}",
                    headers={"Host": "127.0.0.1:7704"},
                )
                self.assertEqual(st_ok, 200)
                self.assertIn("text/html", hdrs.get("Content-Type", ""))
                doc = b"".join(chunks).decode("utf-8")
                for req in (
                    "Google AI Ultra Break-Even ($6.54/day = $199/mo)",
                    "qs: portal graph route",
                    f"session_token={root_tok[:12]}",
                ):
                    self.assertTrue(
                        req in doc,
                        f"Missing {req!r} in {len(doc)}B (head={doc[:120]!r})",
                    )

            st_ch, _ch_h, ch_chunks = srv.dispatch(
                "GET",
                "/quota-graphs?chat=graphchat1",
                headers={"Authorization": f"Bearer {root_tok}"},
            )
            self.assertEqual(st_ch, 200)
            ch_doc = b"".join(ch_chunks).decode("utf-8")
            self.assertTrue(
                "Turn Index (Compress Overnight Gaps)" in ch_doc,
                f"Missing toggle in {len(ch_doc)}B (head={ch_doc[:120]!r})",
            )

            st_hd, hd_hdrs, hd_chunks = srv.dispatch(
                "HEAD",
                "/quota-graphs?days=7",
                headers={"Authorization": f"Bearer {root_tok}"},
            )
            self.assertEqual(st_hd, 200)
            self.assertEqual(b"".join(hd_chunks), b"")
            self.assertGreater(int(hd_hdrs.get("Content-Length") or "0"), 500)

            self.assertEqual(
                self._callJson(srv, "GET", "/quota-graphs?days=0", token=root_tok)[0],
                400,
            )
            self.assertEqual(
                self._callJson(
                    srv, "GET", "/quota-graphs?chat=missing999", token=root_tok
                )[0],
                400,
            )

    def test_createHttpServer(self) -> None:
        """Verify createHttpServer without socket bind and PEP 549 export."""
        importlib.import_module("mxy.qs.web.WebServer")
        self.assertTrue(isinstance(web.WebServer, type))

        with tempfile.TemporaryDirectory() as tmp:
            srv = self._makeServer(tmp)
            httpd = srv.createHttpServer(
                host="127.0.0.1", port=0, bind_and_activate=False
            )
            self.assertIsNotNone(httpd)


if __name__ == "__main__":
    unittest.main()
