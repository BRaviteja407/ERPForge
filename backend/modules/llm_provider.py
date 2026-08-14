"""
LLM provider for ERPForge — Ollama only.

ERPForge uses a single local, key-free LLM served by Ollama. There is no API
key, no per-minute rate limit, and no external dependency: the model runs on
your own machine. This keeps the project fully reproducible offline and matches
the project's design decision to standardise on one local provider.

Requirements:
  * the ``langchain-ollama`` package, and
  * a running Ollama server (the desktop app runs one automatically, or run
    ``ollama serve``) with the model pulled:  ``ollama pull qwen2.5-coder:3b``.

Everything is driven by ``settings`` (env vars), so switching to a bigger local
model on a machine with more RAM is a one-line ``.env`` change
(``OLLAMA_MODEL=qwen2.5-coder:7b``).

Two health helpers are exposed:
  * :func:`check_ollama_health`  — never raises; returns a structured status for
    the ``/api/healthz`` endpoint and the UI status indicator.
  * :func:`verify_ollama_model_availability` — raises ``LLMProviderError`` with an
    actionable message; used as a pipeline preflight so a missing model is caught
    in seconds rather than ~90 seconds into a run.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, List, Optional

from ..config import settings
from ..utils.logger import get_logger

log = get_logger("llm_provider")


class LLMProviderError(RuntimeError):
    """Raised when the Ollama LLM cannot be constructed, with a fix-it message."""


@dataclass
class OllamaHealth:
    """Structured result of a non-raising Ollama health probe."""

    ok: bool
    model: str
    base_url: str
    detail: str
    available_models: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "model": self.model,
            "base_url": self.base_url,
            "detail": self.detail,
            "available_models": self.available_models,
        }


def _build_timeout():
    """
    Build the httpx timeout used for every Ollama call.

    ``read`` is the gap permitted BETWEEN streamed chunks, not the total
    generation time. A long-but-progressing generation is therefore unaffected,
    while a dropped or hung stream fails fast instead of hanging for 20+ minutes
    (the failure mode seen in run_26f25b67b58a.log).
    """
    import httpx

    return httpx.Timeout(
        connect=settings.ollama_connect_timeout_seconds,
        read=settings.ollama_read_timeout_seconds,
        write=settings.ollama_connect_timeout_seconds,
        pool=settings.ollama_connect_timeout_seconds,
    )


def _build_ollama(model: Optional[str], temperature: float) -> Any:
    """
    Local Ollama provider. No API key. Unlimited. Runs on CPU.

    ``num_ctx`` is kept modest to stay within a ~4 GB RAM budget; override it via
    the ``OLLAMA_NUM_CTX`` env var on a larger machine.

    The client timeout is passed via ``client_kwargs`` — ``ChatOllama`` has no
    ``timeout`` field of its own; ``client_kwargs`` is forwarded to the underlying
    ``ollama.Client`` and on to ``httpx.Client``.
    """
    model = model or settings.ollama_model
    base_url = settings.ollama_base_url
    try:
        from langchain_ollama import ChatOllama  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise LLMProviderError(
            "'langchain-ollama' is not installed.\n"
            "  Fix:  pip install langchain-ollama\n"
            "  Then: install Ollama (https://ollama.com/download), start it,\n"
            f"        and run 'ollama pull {model}'."
        ) from exc

    log.info(
        "LLM provider=ollama model=%s base_url=%s connect_timeout=%ss read_timeout=%ss",
        model,
        base_url,
        settings.ollama_connect_timeout_seconds,
        settings.ollama_read_timeout_seconds,
    )
    return ChatOllama(
        model=model,
        temperature=temperature,
        base_url=base_url,
        num_ctx=settings.ollama_num_ctx,
        client_kwargs={"timeout": _build_timeout()},
    )


def get_llm(
    *,
    model: Optional[str] = None,
    temperature: Optional[float] = None,
):
    """
    Return a LangChain chat model backed by local Ollama.

    Args:
        model:       override ``settings.ollama_model``.
        temperature: override ``settings.llm_temperature``.

    Raises:
        LLMProviderError: with an actionable message if construction fails
            (package missing, or Ollama server/model not available).
    """
    temp = settings.llm_temperature if temperature is None else temperature
    return _build_ollama(model, temp)


@lru_cache(maxsize=1)
def get_shared_llm():
    """Cached single instance — avoids reconstructing the client per call."""
    return get_llm()


# ── Health probing ────────────────────────────────────────────────────────────
def _model_is_present(configured: str, available: List[str]) -> bool:
    """
    Decide whether the configured model is among the pulled models.

    Ollama reports fully-qualified names ("qwen2.5-coder:3b"). A user who writes
    the bare name in .env is asking for the ``:latest`` tag, so accept that too.
    """
    if configured in available:
        return True
    if ":" not in configured and f"{configured}:latest" in available:
        return True
    return False


def check_ollama_health(model: Optional[str] = None, *, timeout: float = 5.0) -> OllamaHealth:
    """
    Probe the Ollama server and report whether the configured model is pulled.

    Never raises — returns an :class:`OllamaHealth` describing the outcome. Used
    by ``/api/healthz`` so the UI can show a green/red indicator alongside the
    existing database dot.
    """
    model = model or settings.ollama_model
    base_url = settings.ollama_base_url
    tags_url = f"{base_url.rstrip('/')}/api/tags"

    try:
        import httpx
    except Exception as exc:  # noqa: BLE001
        return OllamaHealth(False, model, base_url, f"httpx unavailable: {exc}")

    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(tags_url)
            resp.raise_for_status()
            data = resp.json()
    except httpx.ConnectError:
        return OllamaHealth(
            False,
            model,
            base_url,
            f"Cannot reach Ollama at {base_url}. Start it with: ollama serve",
        )
    except httpx.TimeoutException:
        return OllamaHealth(
            False,
            model,
            base_url,
            f"Ollama at {base_url} did not respond within {timeout:g}s.",
        )
    except Exception as exc:  # noqa: BLE001
        return OllamaHealth(False, model, base_url, f"Ollama probe failed: {exc}")

    available = [m.get("name", "") for m in (data.get("models") or []) if m.get("name")]

    if not available:
        return OllamaHealth(
            False,
            model,
            base_url,
            f"Ollama is running but has no models. Run: ollama pull {model}",
            available,
        )

    if not _model_is_present(model, available):
        return OllamaHealth(
            False,
            model,
            base_url,
            f"Model '{model}' is not pulled. Run: ollama pull {model}",
            available,
        )

    return OllamaHealth(True, model, base_url, f"model {model} available", available)


def verify_ollama_model_availability(model: Optional[str] = None) -> bool:
    """
    Preflight assertion used by the pipeline coordinator.

    Returns True when the server is reachable and the model is pulled.

    Raises:
        LLMProviderError: with an actionable, user-facing message otherwise.
    """
    health = check_ollama_health(model)
    if not health.ok:
        detail = health.detail
        if health.available_models:
            detail += f"\n  Available models: {', '.join(health.available_models)}"
        raise LLMProviderError(detail)

    log.info("Ollama health check passed: %s at %s", health.model, health.base_url)
    return True
