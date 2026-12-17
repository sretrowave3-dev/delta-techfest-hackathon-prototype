"""Fast multi-provider AI auto-router with latency tracking and circuit-breaker failover."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from config import Settings

logger = logging.getLogger(__name__)

# Models that allocate output tokens to internal reasoning_content before final content.
REASONING_MODEL_MARKERS = ("sarvam-105b", "qwen38", "deepseek", "glm5.3", "kimi-k3", "r1", "o1", "o3")
NON_REASONING_EXCEPTIONS = ("sarvam-105b-conversations",)

REASONING_KEYWORDS = (
    "optimize",
    "slice",
    "twap",
    "iceberg",
    "stress",
    "shock",
    "thin book",
    "hedge",
    "liquidat",
    "compare",
    "explain why",
    "why is",
    "strategy",
    "var ",
    "greek",
    "delta-neutral",
    "iv skew",
    "buy ",
    "buying ",
    "sell ",
    "selling ",
    "long ",
    "short ",
    "risk",
    "evaluate",
)

FAST_KEYWORDS = (
    "price",
    "spread",
    "funding",
    "basis",
    "status",
    "alert",
    "position",
    "health",
    "top ",
    "list ",
    "watch ",
    "unwatch ",
    "stop monitor",
    "start monitor",
)


def _is_reasoning_model(model: str) -> bool:
    low = model.lower()
    if any(ex in low for ex in NON_REASONING_EXCEPTIONS):
        return False
    return any(marker in low for marker in REASONING_MODEL_MARKERS)


def classify_routing_tier(message: str, prefer_fast: bool = False) -> str:
    """Classify a prompt into 'fast' (low-latency) or 'reasoning' (deep/tool-heavy) tier."""
    if prefer_fast:
        return "fast"
    lower = message.strip().lower()
    if any(k in lower for k in REASONING_KEYWORDS):
        return "reasoning"
    if len(lower) <= 80 and any(k in lower for k in FAST_KEYWORDS):
        return "fast"
    if len(lower) <= 45:
        return "fast"
    return "reasoning"


@dataclass(frozen=True)
class AIRoute:
    """Immutable descriptor for one provider+model route (never logged with api_key)."""

    route_id: str
    provider: str
    model: str
    base_url: str
    api_key: str
    auth_header: str  # "api-subscription-key" | "Authorization"
    tier: str  # "fast" | "reasoning" | "both"
    priority: int
    supports_tools: bool = True
    is_reasoning_model: bool = False

    def build_headers(self) -> dict[str, str]:
        if self.auth_header == "api-subscription-key":
            return {
                "api-subscription-key": self.api_key,
                "Content-Type": "application/json",
            }
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }


@dataclass
class RouteHealth:
    """Rolling latency and circuit-breaker telemetry per route."""

    ewma_latency_ms: Optional[float] = None
    success_count: int = 0
    error_count: int = 0
    last_status_code: Optional[int] = None
    last_error: Optional[str] = None
    cooldown_until: float = 0.0
    last_used_at: Optional[datetime] = None

    def is_cooling(self, now_mono: float) -> bool:
        return now_mono < self.cooldown_until

    def record_success(self, latency_ms: float) -> None:
        self.success_count += 1
        self.last_status_code = 200
        self.last_error = None
        self.cooldown_until = 0.0
        self.last_used_at = datetime.now(timezone.utc)
        if self.ewma_latency_ms is None:
            self.ewma_latency_ms = round(latency_ms, 1)
        else:
            # Weight recent response slightly higher for responsive auto-routing
            self.ewma_latency_ms = round(0.45 * latency_ms + 0.55 * self.ewma_latency_ms, 1)

    def record_failure(self, status_code: Optional[int], error_msg: str, now_mono: float) -> None:
        self.error_count += 1
        self.last_status_code = status_code
        self.last_error = error_msg[:180]
        self.last_used_at = datetime.now(timezone.utc)
        if status_code in (401, 403, 404):
            cooldown = 300.0
        elif "empty content" in error_msg.lower():
            cooldown = 120.0
        elif status_code == 429:
            cooldown = 35.0
        else:
            cooldown = 20.0
        self.cooldown_until = now_mono + cooldown


@dataclass
class AIResult:
    """Normalized response from any routed OpenAI-compatible provider."""

    content: str
    tool_calls: list[dict[str, Any]]
    raw_message: dict[str, Any]
    provider: str
    model: str
    route_id: str
    routing_tier: str
    latency_ms: float
    failover_used: bool
    attempted_routes: list[str] = field(default_factory=list)


class AIRouterError(RuntimeError):
    """Raised when every configured AI route fails or cools down."""

    def __init__(self, message: str, attempted_routes: list[str]) -> None:
        super().__init__(message)
        self.attempted_routes = attempted_routes


class AIRouter:
    """Connection-pooled multi-provider AI router with latency-aware automatic failover."""

    def __init__(
        self,
        settings: Settings,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self.settings = settings
        self.routes: list[AIRoute] = self._build_routes(settings)
        self._health: dict[str, RouteHealth] = {r.route_id: RouteHealth() for r in self.routes}
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(max(settings.ai_fast_timeout_seconds, settings.ai_reasoning_timeout_seconds)),
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
            transport=transport,
        )

    @staticmethod
    def _build_routes(settings: Settings) -> list[AIRoute]:
        routes: list[AIRoute] = []
        seen: set[str] = set()

        def add_route(
            provider: str,
            model: str,
            base_url: str,
            api_key: str,
            auth_header: str,
            tier: str,
            priority: int,
            supports_tools: bool = True,
        ) -> None:
            clean_model = model.strip()
            clean_key = api_key.strip()
            if not clean_model or not clean_key:
                return
            rid = f"{provider}:{clean_model}"
            if rid in seen:
                return
            seen.add(rid)
            routes.append(
                AIRoute(
                    route_id=rid,
                    provider=provider,
                    model=clean_model,
                    base_url=base_url.rstrip("/"),
                    api_key=clean_key,
                    auth_header=auth_header,
                    tier=tier,
                    priority=priority,
                    supports_tools=supports_tools,
                    is_reasoning_model=_is_reasoning_model(clean_model),
                )
            )

        # 1. Sarvam AI v2 (low-latency India-hosted hub with 11+ tool-calling models)
        if settings.sarvam_api_key.strip():
            s_base = settings.sarvam_base_url
            s_key = settings.sarvam_api_key
            add_route("sarvam", settings.sarvam_fast_model, s_base, s_key, "api-subscription-key", "fast", 10)
            add_route("sarvam", settings.sarvam_reasoning_model, s_base, s_key, "api-subscription-key", "reasoning", 12)
            for idx, fb_model in enumerate(settings.sarvam_fallback_models.split(",")):
                fb_clean = fb_model.strip()
                if not fb_clean:
                    continue
                # Non-reasoning fallback (e.g. gemma4) doubles as fast+reasoning backup
                tier = "both" if not _is_reasoning_model(fb_clean) else "reasoning"
                add_route("sarvam", fb_clean, s_base, s_key, "api-subscription-key", tier, 20 + idx)

        # 2. Groq (optional ultra-fast cross-provider failover)
        if settings.groq_api_key.strip():
            add_route("groq", settings.groq_fast_model, settings.groq_base_url, settings.groq_api_key, "Authorization", "fast", 11)
            add_route("groq", settings.groq_reasoning_model, settings.groq_base_url, settings.groq_api_key, "Authorization", "reasoning", 14)

        # 3. Gemini OpenAI-compatible endpoint (optional cross-provider failover)
        if settings.gemini_api_key.strip():
            add_route("gemini", settings.gemini_fast_model, settings.gemini_base_url, settings.gemini_api_key, "Authorization", "both", 16)
            add_route("gemini", settings.gemini_reasoning_model, settings.gemini_base_url, settings.gemini_api_key, "Authorization", "reasoning", 17)

        # 4. Generic OpenAI-compatible endpoint (OpenAI / OpenRouter / Ollama / vLLM)
        if settings.llm_api_key.strip():
            if settings.llm_fast_model.strip():
                add_route("openai_compat", settings.llm_fast_model, settings.llm_base_url, settings.llm_api_key, "Authorization", "fast", 13)
            add_route("openai_compat", settings.llm_model, settings.llm_base_url, settings.llm_api_key, "Authorization", "both", 18)

        return routes

    @property
    def has_routes(self) -> bool:
        return bool(self.routes)

    async def close(self) -> None:
        await self._client.aclose()

    def _select_candidates(self, tier: str, require_tools: bool) -> list[AIRoute]:
        now_mono = time.monotonic()
        pool = [r for r in self.routes if (not require_tools or r.supports_tools)]
        if not pool:
            return []

        def sort_key(route: AIRoute) -> tuple[int, int, int, float, int]:
            health = self._health[route.route_id]
            cooling_rank = 1 if health.is_cooling(now_mono) else 0
            tier_match = 0 if (route.tier == tier or route.tier == "both") else 1
            # Prefer non-thinking models first when healthy so interactive UX never stalls on hidden reasoning
            thinking_rank = 1 if (route.is_reasoning_model and self.settings.ai_auto_routing) else 0
            if self.settings.ai_auto_routing and health.ewma_latency_ms is not None and not health.is_cooling(now_mono):
                latency_key = health.ewma_latency_ms + route.priority * 1.5
            else:
                latency_key = float(route.priority) * 100.0
            return (cooling_rank, tier_match, thinking_rank, latency_key, route.priority)

        return sorted(pool, key=sort_key)

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tier: str = "fast",
        tools: Optional[list[dict[str, Any]]] = None,
        tool_choice: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: Optional[int] = None,
        max_total_seconds: Optional[float] = None,
    ) -> AIResult:
        """Execute chat completion across ordered routes with strict total deadline and failover."""
        candidates = self._select_candidates(tier=tier, require_tools=bool(tools))
        if not candidates:
            raise AIRouterError("No AI provider routes configured.", attempted_routes=[])

        attempted: list[str] = []
        errors: list[str] = []
        per_attempt_timeout = (
            self.settings.ai_fast_timeout_seconds
            if tier == "fast"
            else self.settings.ai_reasoning_timeout_seconds
        )
        total_budget = (
            self.settings.ai_max_total_timeout_seconds
            if max_total_seconds is None
            else max_total_seconds
        )
        deadline = time.monotonic() + max(1.0, total_budget)

        for route in candidates:
            remaining = deadline - time.monotonic()
            if remaining <= 0.25:
                errors.append("total_timeout_budget_exhausted")
                break
            attempt_timeout = min(per_attempt_timeout, remaining)

            attempted.append(route.route_id)
            effective_max_tokens = max_tokens
            if effective_max_tokens is None:
                effective_max_tokens = 1200 if route.is_reasoning_model else (220 if tier == "fast" else 480)
            elif route.is_reasoning_model:
                # Give thinking models ample room so final content is never truncated empty
                effective_max_tokens = max(effective_max_tokens, 900)

            body: dict[str, Any] = {
                "model": route.model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": effective_max_tokens,
            }
            if tools:
                body["tools"] = tools
                body["tool_choice"] = tool_choice or "auto"

            endpoint = f"{route.base_url}/chat/completions"
            t0 = time.perf_counter()
            now_mono = time.monotonic()
            health = self._health[route.route_id]
            try:
                resp = await self._client.post(
                    endpoint,
                    headers=route.build_headers(),
                    json=body,
                    timeout=attempt_timeout,
                )
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            except Exception as exc:
                msg = f"{type(exc).__name__}: {exc}"
                health.record_failure(None, msg, now_mono)
                errors.append(f"{route.route_id} -> {msg}")
                logger.warning("AI route %s failed (%s); failing over.", route.route_id, msg)
                continue

            if resp.status_code >= 400:
                snippet = resp.text[:160].replace("\n", " ")
                health.record_failure(resp.status_code, f"HTTP {resp.status_code}: {snippet}", now_mono)
                errors.append(f"{route.route_id} -> HTTP {resp.status_code}")
                logger.warning("AI route %s returned HTTP %s; failing over.", route.route_id, resp.status_code)
                continue

            try:
                data = resp.json()
                choice_msg = data["choices"][0]["message"]
                content = (choice_msg.get("content") or "").strip()
                tool_calls = choice_msg.get("tool_calls") or []
            except Exception as exc:
                msg = f"Invalid completion payload: {exc}"
                health.record_failure(resp.status_code, msg, now_mono)
                errors.append(f"{route.route_id} -> {msg}")
                continue

            if not content and not tool_calls:
                msg = "Empty content and no tool_calls"
                health.record_failure(resp.status_code, msg, now_mono)
                errors.append(f"{route.route_id} -> {msg}")
                continue

            health.record_success(latency_ms)
            sanitized_msg: dict[str, Any] = {"role": "assistant", "content": content}
            if tool_calls:
                sanitized_msg["tool_calls"] = tool_calls

            return AIResult(
                content=content,
                tool_calls=tool_calls,
                raw_message=sanitized_msg,
                provider=route.provider,
                model=route.model,
                route_id=route.route_id,
                routing_tier=tier,
                latency_ms=latency_ms,
                failover_used=len(attempted) > 1,
                attempted_routes=attempted,
            )

        raise AIRouterError(
            f"All AI routes failed ({'; '.join(errors[:4])})",
            attempted_routes=attempted,
        )

    def get_status(self) -> dict[str, Any]:
        """Return safe router telemetry with zero secrets."""
        now_mono = time.monotonic()
        routes_info: list[dict[str, Any]] = []
        for route in self.routes:
            h = self._health[route.route_id]
            routes_info.append(
                {
                    "route_id": route.route_id,
                    "provider": route.provider,
                    "model": route.model,
                    "tier": route.tier,
                    "is_reasoning_model": route.is_reasoning_model,
                    "supports_tools": route.supports_tools,
                    "priority": route.priority,
                    "ewma_latency_ms": h.ewma_latency_ms,
                    "success_count": h.success_count,
                    "error_count": h.error_count,
                    "cooling_down": h.is_cooling(now_mono),
                    "last_status_code": h.last_status_code,
                    "last_error": h.last_error,
                }
            )
        return {
            "auto_routing_enabled": self.settings.ai_auto_routing,
            "providers_configured": self.settings.configured_ai_providers,
            "total_routes": len(self.routes),
            "fallback_mode": "local_copilot",
            "routes": routes_info,
        }
