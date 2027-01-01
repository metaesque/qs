"""LAN-only local-farm interactive diary companion session client."""

import datetime
import json
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence
from urllib import request as url_request

from .DiaryContextLoader import DiaryContextLoader
from .DiaryStore import DiaryStore
from .LanEndpointGuard import LanEndpointGuard
from mxy import qs  # Paths


class DiarySession:
    """Runs fail-closed LAN-only LLM turns and persists them as SENSITIVE."""

    DEFAULT_MODEL = "complex-model"
    DEFAULT_TIMEOUT_SEC = 120.0

    def __init__(
        self,
        paths: Optional[Any] = None,
        *,
        api_base: Optional[str] = None,
        model: str = DEFAULT_MODEL,
        persona: str = "supportive",
        facets: Optional[Sequence[str]] = None,
        allow_cloud: bool = False,
        local_qs_dir: Optional[str | Path] = None,
        environ: Optional[Mapping[str, str]] = None,
        http_fn: Optional[Callable[[str, Mapping[str, Any], Mapping[str, str], float], Dict[str, Any]]] = None,
        clock_fn: Optional[Callable[[], datetime.datetime]] = None,
        session_id: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    ) -> None:
        """Validate LAN route, load local persona/context, and bind DiaryStore."""
        self.paths = paths if paths is not None else qs.Paths()
        self._environ: Mapping[str, str] = (
            environ if environ is not None else os.environ
        )
        resolved_url = LanEndpointGuard.resolveUrl(
            explicit_url=api_base, environ=self._environ, allow_cloud=allow_cloud
        )
        self._route = LanEndpointGuard.validateRoute(
            resolved_url, model, allow_cloud=allow_cloud
        )
        self.api_base: str = str(self._route["url"])
        self.model: str = str(self._route["model"])
        self.persona: str = str(persona or "supportive").strip().lower() or "supportive"
        self.facets: Optional[List[str]] = list(facets) if facets is not None else None
        self.timeout_sec: float = float(timeout_sec)
        self._api_key: str = str(
            api_key
            if api_key is not None
            else (
                self._environ.get("LITELLM_MASTER_KEY")
                or self._environ.get("OPENAI_API_KEY")
                or "local-diary"
            )
        )
        self._http_fn = http_fn or self._defaultPostJson
        self.loader = DiaryContextLoader(
            paths=self.paths, local_qs_dir=local_qs_dir, environ=self._environ
        )
        self.store = DiaryStore(
            paths=self.paths,
            local_qs_dir=local_qs_dir,
            environ=self._environ,
            clock_fn=clock_fn,
        )
        self._prompt_doc = self.loader.buildSystemPrompt(self.persona)
        self.session_id: str = session_id or self.store.mintSessionId(
            seed=f"{self.persona}:{self.model}"
        )
        self._messages: List[Dict[str, str]] = [
            {"role": "system", "content": self._prompt_doc["system_prompt"]}
        ]
        existing = self.store.loadSession(self.session_id)
        if existing:
            for turn in existing.get("turns") or ():
                if turn.get("prompt"):
                    self._messages.append({"role": "user", "content": str(turn["prompt"])})
                if turn.get("response"):
                    self._messages.append(
                        {"role": "assistant", "content": str(turn["response"])}
                    )

    @staticmethod
    def _defaultPostJson(
        url: str,
        payload: Mapping[str, Any],
        headers: Mapping[str, str],
        timeout: float,
    ) -> Dict[str, Any]:
        """POST JSON payload via stdlib urllib and return parsed JSON object."""
        data = json.dumps(payload).encode("utf-8")
        req = url_request.Request(url, data=data, headers=dict(headers), method="POST")
        with url_request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        loaded = json.loads(raw)
        if not isinstance(loaded, Mapping):
            raise ValueError("Diary LLM endpoint returned non-object JSON payload.")
        return dict(loaded)

    @staticmethod
    def _extractReply(resp_json: Mapping[str, Any]) -> tuple[str, str]:
        """Extract assistant reply text and optional reasoning trace."""
        choices = resp_json.get("choices") or ()
        if not choices or not isinstance(choices[0], Mapping):
            raise ValueError("Diary LLM response missing choices[0].")
        msg = choices[0].get("message")
        if not isinstance(msg, Mapping):
            raise ValueError("Diary LLM response missing choices[0].message.")
        content = str(msg.get("content") or "").strip()
        reasoning = str(
            msg.get("reasoning_content") or msg.get("reasoning") or ""
        ).strip()
        return content, reasoning

    def routeInfo(self) -> Dict[str, Any]:
        """Return validated LAN route, persona, and active session metadata."""
        return {
            **self._route,
            "session_id": self.session_id,
            "persona": self.persona,
            "persona_source": self._prompt_doc["persona_source"],
            "context_sources": list(self._prompt_doc["context_sources"]),
        }

    def systemPrompt(self) -> str:
        """Return assembled Turn-1 system prompt with local longitudinal context."""
        return str(self._prompt_doc["system_prompt"])

    def history(self) -> List[Dict[str, str]]:
        """Return shallow copy of active conversation messages."""
        return [dict(m) for m in self._messages]

    def sendTurn(
        self,
        prompt: str,
        *,
        facets: Optional[Sequence[str]] = None,
        title: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Send one user turn to the local-farm LLM and persist as SENSITIVE."""
        clean_prompt = str(prompt or "").strip()
        if not clean_prompt:
            raise ValueError("Diary prompt must be non-empty.")
        req_msgs = [*self._messages, {"role": "user", "content": clean_prompt}]
        endpoint = f"{self.api_base}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
        }
        payload = {"model": self.model, "messages": req_msgs}
        resp_json = self._http_fn(endpoint, payload, headers, self.timeout_sec)
        reply, reasoning = self._extractReply(resp_json)
        self._messages.append({"role": "user", "content": clean_prompt})
        self._messages.append({"role": "assistant", "content": reply})
        persisted = self.store.appendTurn(
            self.session_id,
            clean_prompt,
            reply,
            reasoning=reasoning,
            persona=self.persona,
            model=self.model,
            facets=facets if facets is not None else self.facets,
            title=title,
        )
        return {
            "session_id": self.session_id,
            "turn_index": persisted["turn_index"],
            "prompt": clean_prompt,
            "response": reply,
            "reasoning": reasoning,
            "privacy_tier": persisted["privacy_tier"],
            "facets": persisted["facets"],
            "session_path": persisted["session_path"],
            "tier2_days_dir": persisted["tier2_days_dir"],
        }
