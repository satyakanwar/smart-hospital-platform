"""Model access with budgets, timeouts, token metrics and clean failure (agents fall back to rules)."""
from __future__ import annotations

import asyncio
import logging
from datetime import date
from typing import TypeVar

from pydantic import BaseModel

from sh_common.metrics import M
from sh_common.telemetry import tracer

from .config import settings

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
_usage: dict[tuple[str, date], int] = {}


class LLMUnavailable(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code


def _build_model():
    if settings.llm_provider == "azure" and settings.aoai_endpoint:
        from langchain_openai import AzureChatOpenAI

        kwargs = dict(azure_endpoint=settings.aoai_endpoint, azure_deployment=settings.chat_deployment,
                      model=settings.chat_model, api_version=settings.aoai_api_version,
                      max_tokens=settings.max_tokens_per_request, timeout=settings.llm_timeout_s, max_retries=2)
        if settings.chat_model.startswith(("gpt-5", "gpt-6", "o")):
            # Reasoning models: no custom temperature; keep reasoning short so agent replies stay fast and cheap.
            # Reasoning tokens count towards max_completion_tokens, hence the larger budget.
            kwargs.update(reasoning_effort=settings.reasoning_effort,
                          max_tokens=settings.max_tokens_per_request * 3)
        else:
            kwargs["temperature"] = 0.1
        if settings.aoai_api_key:
            kwargs["api_key"] = settings.aoai_api_key
        else:
            from azure.identity import DefaultAzureCredential, get_bearer_token_provider

            kwargs["azure_ad_token_provider"] = get_bearer_token_provider(
                DefaultAzureCredential(), "https://cognitiveservices.azure.com/.default")
        return AzureChatOpenAI(**kwargs)
    if settings.llm_provider == "ollama":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(base_url=settings.ollama_base_url, api_key="ollama", model=settings.ollama_model,
                          temperature=0.1, max_tokens=settings.max_tokens_per_request, timeout=settings.llm_timeout_s)
    return None


_model = None
_model_built = False


def model():
    global _model, _model_built
    if not _model_built:
        _model, _model_built = _build_model(), True
    return _model


class LLM:
    def __init__(self, agent: str) -> None:
        self.agent = agent

    @property
    def available(self) -> bool:
        return model() is not None

    def _check_budget(self) -> None:
        if _usage.get((self.agent, date.today()), 0) >= settings.daily_token_budget:
            M.llm_errors().add(1, {"code": "budget"})
            raise LLMUnavailable("LLM_BUDGET", "daily token budget reached")

    async def structured(self, schema: type[T], system: str, user: str) -> T:
        m = model()
        if m is None:
            raise LLMUnavailable("LLM_DISABLED", "no model configured")
        self._check_budget()
        with tracer().start_as_current_span("llm.call") as span:
            span.set_attribute("deployment", settings.chat_deployment)
            span.set_attribute("agent", self.agent)
            try:
                runnable = m.with_structured_output(schema, include_raw=True)
                out = await asyncio.wait_for(runnable.ainvoke([("system", system), ("human", user)]),
                                             timeout=settings.llm_timeout_s)
            except asyncio.TimeoutError as exc:
                M.llm_errors().add(1, {"code": "timeout"})
                raise LLMUnavailable("LLM_TIMEOUT") from exc
            except Exception as exc:  # openai.RateLimitError, auth, content filter, network ...
                code = "429" if "RateLimit" in type(exc).__name__ or "429" in str(exc) else (
                    "filter" if "content_filter" in str(exc) else type(exc).__name__)
                M.llm_errors().add(1, {"code": code})
                log.warning("llm.error", extra={"agent": self.agent, "error_code": f"LLM_{code}"})
                raise LLMUnavailable(f"LLM_{code}") from exc
            usage = getattr(out.get("raw"), "usage_metadata", None) or {}
            tin, tout = int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))
            span.set_attribute("tokens_in", tin)
            span.set_attribute("tokens_out", tout)
            M.llm_tokens().add(tin, {"deployment": settings.chat_deployment, "kind": "prompt", "agent": self.agent})
            M.llm_tokens().add(tout, {"deployment": settings.chat_deployment, "kind": "completion",
                                      "agent": self.agent})
            _usage[(self.agent, date.today())] = _usage.get((self.agent, date.today()), 0) + tin + tout
            if out.get("parsing_error") or out.get("parsed") is None:
                M.llm_errors().add(1, {"code": "parse"})
                raise LLMUnavailable("LLM_PARSE", str(out.get("parsing_error"))[:200])
            return out["parsed"]
