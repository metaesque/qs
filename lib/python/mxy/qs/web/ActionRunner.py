"""Declarative root /actionz registration and execution runner for WebServer."""

import sys
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from mxy.qs import memory  # MemoryHarvester, TwinCompiler
from mxy.qs.takeout.gemini import catalog  # IndexCompiler


class ActionRunner:
    """Registers and executes root-only /actionz portal actions for qs/web."""

    SUBCOMMAND_MAP = {
        "harvest_memories": "harvest-memories",
        "compile_twin": "story-weaver",
        "refresh_chat_indexes": "index-chats",
    }

    def __init__(
        self,
        paths: Any,
        data_service: Any,
        borg: Any,
        cli_runner: Optional[
            Callable[[List[str], float], Tuple[int, str, str]]
        ] = None,
    ) -> None:
        """Bind Paths, DataService, BorgWebServer, and optional CLI runner."""
        self.paths = paths
        self.data_service = data_service
        self.borg = borg
        self._cli_runner = cli_runner

    @classmethod
    def defaultSpecs(cls) -> Tuple[Dict[str, Any], ...]:
        """Return declarative Borg /actionz descriptors for qs_takeout.py."""
        return (
            {
                "id": "harvest_memories",
                "title": "Harvest Corpus Memories and Stories",
                "description": (
                    "Scan Layer-A summary.md trees and upsert MEM and STORY records."
                ),
                "kind": "cli",
                "bin_script": "qs_takeout.py",
                "write_roles": ("root",),
                "write_scope": "qs:admin",
                "params": [
                    {
                        "name": "dry_run",
                        "flag": "--dry-run",
                        "type": "bool",
                        "default": False,
                    },
                    {
                        "name": "no_default_audiox",
                        "flag": "--no-default-audiox",
                        "type": "bool",
                        "default": False,
                    },
                    {
                        "name": "audiox_dir",
                        "flag": "--audiox-dir",
                        "type": "str",
                    },
                ],
            },
            {
                "id": "compile_twin",
                "title": "Recompile Story Weaver Digital Twin Packs",
                "description": (
                    "Compile privacy-tiered Story Weaver packs and refresh artifacts."
                ),
                "kind": "cli",
                "bin_script": "qs_takeout.py",
                "write_roles": ("root",),
                "write_scope": "qs:admin",
                "params": [
                    {
                        "name": "harvest",
                        "flag": "--harvest",
                        "type": "bool",
                        "default": False,
                    },
                    {
                        "name": "tier",
                        "flag": "--tier",
                        "type": "str",
                        "choices": list(memory.TwinCompiler.TIERS),
                    },
                ],
            },
            {
                "id": "refresh_chat_indexes",
                "title": "Refresh WORKSPACE_CHATS.md and Monthly Shards",
                "description": (
                    "Recompile root WORKSPACE_CHATS.md and monthly turn shards."
                ),
                "kind": "cli",
                "bin_script": "qs_takeout.py",
                "write_roles": ("root",),
                "write_scope": "qs:admin",
                "params": [
                    {"name": "account", "flag": "--account", "type": "str"}
                ],
            },
        )

    def registerDefaults(self) -> int:
        """Register default root-only QS action descriptors on BorgWebServer."""
        specs = self.defaultSpecs()
        for spec in specs:
            self.borg.register_action(spec)
        return len(specs)

    def normPrincipal(self, principal: Mapping[str, Any]) -> Dict[str, Any]:
        """Backfill RolePolicyEngine read/write scopes on principals."""
        out = dict(principal or {})
        is_auth = bool(out.get("authenticated"))
        is_preview = str(out.get("auth_method") or "") == "preview_token"
        if is_auth and not is_preview and "write_scopes" not in out:
            expanded = self.borg.policy.expand_roles(out.get("roles") or ())
            r_scopes, w_scopes = self.borg.policy.effective_scopes(expanded)
            out["roles"] = sorted(expanded)
            out.setdefault("read_scopes", sorted(r_scopes))
            out["write_scopes"] = sorted(w_scopes)
        return out

    def listActions(self, principal: Mapping[str, Any]) -> Dict[str, Any]:
        """List declarative /actionz descriptors permitted for principal."""
        return self.borg.list_actions(self.normPrincipal(principal))

    def runInProcess(
        self, action_id: str, params: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Execute validated root action in-process and re-stage bundle."""
        if action_id == "harvest_memories":
            extra = [params["audiox_dir"]] if params.get("audiox_dir") else None
            harvester = memory.MemoryHarvester(
                paths=self.paths, store=self.data_service.memory_store
            )
            res = harvester.harvestCorpus(
                extra_roots=extra,
                include_default_audiox=not bool(
                    params.get("no_default_audiox", False)
                ),
                dry_run=bool(params.get("dry_run", False)),
            )
            if not res["dry_run"]:
                self.data_service.twin_compiler.compileAll(harvest_first=False)
                self.data_service.stageArtifacts(compile_missing=False)
            return res

        if action_id == "compile_twin":
            tiers = [str(params["tier"])] if params.get("tier") else None
            res = self.data_service.twin_compiler.compileAll(
                harvest_first=bool(params.get("harvest", False)), tiers=tiers
            )
            stage = self.data_service.stageArtifacts(compile_missing=False)
            return {**res, "staged_count": stage["staged_count"]}

        if action_id == "refresh_chat_indexes":
            idx = catalog.IndexCompiler.compileIndexes(
                paths=self.paths, account=params.get("account")
            )
            return {
                "indexed_chat_count": idx["indexed_chat_count"],
                "root_rel_path": self.paths.lexicalRel(idx["root_path"]),
                "shard_count": len(idx["shard_paths"]),
            }
        raise ValueError(f"Unsupported action: {action_id}")

    def _runViaCli(
        self,
        action_id: str,
        spec: Mapping[str, Any],
        raw_params: Mapping[str, Any],
    ) -> Tuple[int, Dict[str, Any]]:
        """Invoke custom cli_runner subprocess seam for action_id."""
        assert self._cli_runner is not None
        script = self.paths.binDir() / "qs_takeout.py"
        argv = [sys.executable, str(script), self.SUBCOMMAND_MAP[action_id]]
        for p_spec in spec["params"]:
            val = raw_params.get(p_spec["name"])
            if val is None or val == "":
                continue
            if p_spec["type"] == "bool":
                if bool(val):
                    argv.append(p_spec["flag"])
            else:
                argv.extend([p_spec["flag"], str(val)])
        rc, out_txt, err_txt = self._cli_runner(argv, 60.0)
        return (200 if rc == 0 else 500), {
            "ok": rc == 0,
            "action_id": action_id,
            "exit_code": rc,
            "stdout": out_txt,
            "stderr": err_txt,
        }

    def execute(
        self,
        principal: Mapping[str, Any],
        action_id: str,
        payload: Optional[Mapping[str, Any]] = None,
    ) -> Tuple[int, Dict[str, Any]]:
        """Authorize root action via BorgWebServer.list_actions and execute."""
        norm_p = self.normPrincipal(principal)
        if not bool(norm_p.get("authenticated")):
            return 401, {"ok": False, "error": "Authentication required."}
        permitted = {
            act["id"]: act
            for act in self.borg.list_actions(norm_p).get("actions", ())
        }
        clean_id = str(action_id or "").strip()
        if clean_id not in permitted:
            return 403, {"ok": False, "error": "Action not permitted."}

        raw_params = (payload or {}).get("params", payload or {})
        if not isinstance(raw_params, Mapping):
            return 400, {
                "ok": False,
                "error": "Action params must be a JSON object.",
            }
        spec = permitted[clean_id]
        allowed_names = {p["name"] for p in spec["params"]}
        unknown = sorted(set(raw_params.keys()) - allowed_names)
        if unknown:
            return 400, {
                "ok": False,
                "error": f"Unknown parameter(s): {', '.join(unknown)}",
            }
        for p_spec in spec["params"]:
            choices = p_spec.get("choices")
            val = raw_params.get(p_spec["name"])
            if val is not None and val != "" and choices and val not in choices:
                return 400, {
                    "ok": False,
                    "error": f"Invalid {p_spec['name']}: {val!r}",
                }

        if self._cli_runner is not None:
            return self._runViaCli(clean_id, spec, raw_params)

        try:
            result = self.runInProcess(clean_id, raw_params)
        except ValueError as exc:
            return 400, {"ok": False, "error": str(exc)}
        return 200, {"ok": True, "action_id": clean_id, "result": result}

    # Legacy snake_case compatibility aliases.
    default_action_specs = defaultSpecs
    register_default_actions = registerDefaults
    normalize_principal = normPrincipal
    list_actions = listActions
    run_in_process = runInProcess
    _run_via_cli = _runViaCli
