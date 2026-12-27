#!/usr/bin/env python3
"""Unit tests for mxy.qs.web.DataService and QsWebDataService shim."""

import importlib
from pathlib import Path
import sys
import tempfile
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
from mxy.core import web as common_web  # noqa: E402  # RolePolicyEngine
from mxy.qs import web  # noqa: E402  # DataService
from mxy.qs.takeout.gemini import model, store  # noqa: E402  # Chat, Prompt, Response, Turn, IntermediaryStore

_RolePolicy = getattr(
    common_web.RolePolicyEngine,
    "RolePolicyEngine",
    common_web.RolePolicyEngine,
)


class TestDataService(unittest.TestCase):
    """Verify DataService RBAC tiers, staging, chat costs, and quota APIs."""

    ROOT = {
        "authenticated": True,
        "sub": "operator@example.com",
        "roles": ["root"],
        "auth_method": "session",
    }
    PREVIEW_ROOT = {
        "authenticated": True,
        "sub": "operator@example.com",
        "roles": ["root"],
        "auth_method": "preview_token",
    }
    FAMILY = {
        "authenticated": True,
        "sub": "todd@hq.example.com",
        "roles": ["family"],
        "auth_method": "session",
    }
    ANON = {
        "authenticated": False,
        "sub": "anonymous",
        "roles": ["public"],
        "auth_method": "anonymous",
    }

    @classmethod
    def _makeService(cls, tmp: str) -> web.DataService:
        """Create isolated DataService inside a resolved temporary workspace."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests", "web"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})
        policy = _RolePolicy()
        policy.bind_user("operator@example.com", ("root",))
        policy.bind_user("todd@hq.example.com", ("family",))
        return web.DataService(
            paths=paths,
            policy=policy,
            clockFn=lambda: 1796580000.0,
        )

    @staticmethod
    def _seedCostChats(svc: web.DataService) -> None:
        """Seed multi-model turns so KV-cached, Stateless, and model costs diverge."""
        istore = store.IntermediaryStore(svc.paths, "wade")
        t1 = model.Turn(
            chat_id="webchat1",
            timestamp_iso="2026-12-06T12:00:00Z",
            timestamp_utc="2026-12-06T12:00:00Z",
            timestamp_epoch=1796558400.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt(
                "[XHIGH]\nInspect microgrid busbar architecture.",
                token_count=40_000,
                token_count_source="rust_tokenizer",
            ),
            response=model.Response(
                "Verified 800 VDC architecture.",
                token_count=4_000,
                token_count_source="rust_tokenizer",
            ),
            turn_index=1,
            thinking_markdown="- Checked busbar specs",
            prompt_tokens=40_000,
            response_tokens=4_000,
            total_tokens=44_000,
            token_count_source="rust_tokenizer",
            model_slug="gemini-4-carbon",
        )
        t2 = model.Turn(
            chat_id="webchat1",
            timestamp_iso="2026-12-06T12:05:00Z",
            timestamp_utc="2026-12-06T12:05:00Z",
            timestamp_epoch=1796558700.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt(
                "[HIGH]\nConfirm breaker clearing curves.",
                token_count=10_000,
                token_count_source="rust_tokenizer",
            ),
            response=model.Response(
                "ABB SACE Infinitus verified.",
                token_count=2_000,
                token_count_source="rust_tokenizer",
            ),
            turn_index=2,
            prompt_tokens=10_000,
            response_tokens=2_000,
            total_tokens=12_000,
            token_count_source="rust_tokenizer",
            model_slug="gemini-4-neon",
        )
        istore.upsertChats(
            [
                model.Chat(
                    chat_id="webchat1",
                    account="wade",
                    title="hcip: microgrid check",
                    turns=[t1, t2],
                )
            ]
        )

    def test_isAuthRoot(self) -> None:
        """Verify isAuthRoot and requireRoot reject anonymous, family, preview."""
        self.assertTrue(web.DataService.isAuthRoot(self.ROOT))
        self.assertFalse(web.DataService.isAuthRoot(self.PREVIEW_ROOT))
        self.assertFalse(web.DataService.isAuthRoot(self.FAMILY))
        self.assertFalse(web.DataService.isAuthRoot(self.ANON))

        web.DataService.requireRoot(self.ROOT)
        for denied in (self.PREVIEW_ROOT, self.FAMILY, self.ANON, None):
            with self.assertRaises(PermissionError):
                web.DataService.requireRoot(denied)

    def test_allowedTiers(self) -> None:
        """Verify allowedTiers projects public, family, and full root unions."""
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._makeService(tmp)
            self.assertEqual(svc.allowedTiers(self.ANON), ["public"])
            self.assertEqual(
                svc.allowedTiers(self.FAMILY), ["public", "family"]
            )
            self.assertEqual(
                svc.allowedTiers(self.ROOT),
                ["public", "family", "advisor", "private"],
            )

    def test_stageArtifacts(self) -> None:
        """Verify stageArtifacts populates BlobStore and twinView enforces RBAC."""
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._makeService(tmp)
            staged = svc.stageArtifacts(compile_missing=True)
            self.assertGreaterEqual(staged["staged_count"], 22)

            fam_view = svc.twinView(self.FAMILY, tier="family")
            self.assertEqual(fam_view["tier"], "family")
            self.assertEqual(len(fam_view["documents"]), 5)

            with self.assertRaises(PermissionError):
                svc.twinView(self.FAMILY, tier="private")

    def test_upsertMemory(self) -> None:
        """Verify upsertMemory, tier-filtered queryMemories, and archiveMemory."""
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._makeService(tmp)
            up = svc.upsertMemory(
                self.ROOT,
                {
                    "records": [
                        {
                            "kind": "MEM",
                            "scope": "user",
                            "category": "notation",
                            "slug": "pub_meta",
                            "summary": "Public Meta(X) framing.",
                            "privacy_tier": "public",
                        },
                        {
                            "kind": "MEM",
                            "scope": "user",
                            "category": "preference",
                            "slug": "priv_key",
                            "summary": "Private wallet note.",
                            "privacy_tier": "private",
                        },
                    ]
                },
            )
            self.assertTrue(up["ok"])
            self.assertEqual(svc.queryMemories(self.ANON)["count"], 1)
            self.assertEqual(svc.queryMemories(self.ROOT)["count"], 2)

            arch = svc.archiveMemory(self.ROOT, slug="pub_meta")
            self.assertEqual(arch["archive"]["updated"], 1)
            self.assertEqual(svc.queryMemories(self.ANON)["count"], 0)
            self.assertEqual(
                svc.queryMemories(self.ROOT, include_archived=True)["count"], 2
            )

    def test_chatsOverview(self) -> None:
        """Verify chatsOverview cost rollups and inspectChat per-turn USD."""
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._makeService(tmp)
            self._seedCostChats(svc)

            with self.assertRaises(PermissionError):
                svc.listChats(self.FAMILY)

            self.assertEqual(svc.listChats(self.ROOT)["total_matched"], 1)
            ov = svc.chatsOverview(self.ROOT)
            self.assertEqual(ov["totals"]["chat_count"], 1)
            self.assertTrue("cost_summary" in ov)
            rec = ov["recent_chats"][0]
            self.assertGreater(rec["kv_cached_calibrated_usd"], 0.0)
            self.assertLess(
                rec["kv_cached_calibrated_usd"], rec["uncached_calibrated_usd"]
            )

            ins = svc.inspectChat(self.ROOT, chat_selector="webchat1")
            self.assertEqual(ins["total_turns"], 2)
            self.assertTrue("cost_summary" in ins)
            self.assertEqual(len(ins["subscription_shares"]), 3)
            t2_cost = ins["turns"][1]["cost"]
            assert t2_cost is not None
            self.assertTrue(t2_cost["kv_cache_hit"])
            self.assertLess(
                t2_cost["kv_cached_calibrated_usd"],
                t2_cost["uncached_calibrated_usd"],
            )

            srch = svc.searchChats(self.ROOT, pattern="microgrid")
            self.assertGreaterEqual(len(srch["matches"]), 1)

    def test_quotaDashboard(self) -> None:
        """Verify quotaDashboard, model breakdowns, filters, and quotaChats."""
        importlib.import_module("mxy.qs.web.DataService")
        self.assertTrue(isinstance(web.DataService, type))

        with tempfile.TemporaryDirectory() as tmp:
            svc = self._makeService(tmp)
            self._seedCostChats(svc)
            with self.assertRaises(PermissionError):
                svc.quotaChats(self.FAMILY)

            rep = svc.quotaDashboard(self.ROOT, days=7.0, by_model=True)
            self.assertTrue("summary_cards" in rep)
            self.assertEqual(rep["summary_cards"]["model_count"], 2)
            slugs = {r["model_slug"] for r in rep["model_breakdown"]}
            self.assertEqual(slugs, {"gemini-4-carbon", "gemini-4-neon"})
            fmt_buf = rep["formatted_report"]
            self.assertTrue(
                "Per-Model Gemini 4" in fmt_buf,
                f"Missing model table in {len(fmt_buf)}B (head={fmt_buf[:120]!r})",
            )

            carb_only = svc.quotaDashboard(
                self.ROOT, days=7.0, model="Gemini 4 Carbon"
            )
            self.assertEqual(carb_only["totals"]["turn_count"], 1)
            self.assertEqual(carb_only["model_filter"], "gemini-4-carbon")

            by_chat = svc.quotaChats(
                self.ROOT, days=14.0, top_chats=5, model="gemini-4-neon"
            )
            self.assertTrue(by_chat["by_chat"])
            self.assertEqual(len(by_chat["chat_rollups"]), 1)
            self.assertEqual(by_chat["chat_rollups"][0]["turn_count"], 1)

            single = svc.get_quota_chats(self.ROOT, chat_selector="webchat1")
            self.assertEqual(single["mode"], "single_chat")
            self.assertEqual(len(single["selected_chats"][0]["turns"]), 2)

    def test_quotaGraphsHtml(self) -> None:
        """Verify quotaGraphsHtml RBAC, Ultra ROI portfolio, and chat view."""
        with tempfile.TemporaryDirectory() as tmp:
            svc = self._makeService(tmp)
            self._seedCostChats(svc)
            for denied in (self.FAMILY, self.PREVIEW_ROOT, self.ANON):
                with self.assertRaises(PermissionError):
                    svc.quotaGraphsHtml(denied)
            with self.assertRaises(ValueError):
                svc.quotaGraphsHtml(self.ROOT, days=0.0)

            port_doc = svc.quotaGraphsHtml(
                self.ROOT, days=7.0, session_token="tok_abc"
            )
            for req in (
                "Google AI Ultra Break-Even ($6.54/day = $199/mo)",
                "hcip: microgrid check",
                "token=tok_abc",
                "/quota-graphs?days=30",
            ):
                self.assertTrue(
                    req in port_doc,
                    f"Missing {req!r} in {len(port_doc)}B (head={port_doc[:120]!r})",
                )

            chat_doc = svc.render_quota_graphs_html(
                self.ROOT, chat_selector="webchat1"
            )
            for req in (
                "Wall-Clock Timestamp",
                "Turn Index (Compress Overnight Gaps)",
                "gemini-4-carbon",
            ):
                self.assertTrue(
                    req in chat_doc,
                    f"Missing {req!r} in {len(chat_doc)}B (head={chat_doc[:120]!r})",
                )


if __name__ == "__main__":
    unittest.main()
