"""
Shared utility: call any LLM chain/model with automatic retry on transient errors.

Retries on:
  - 429 rate-limit errors (hosted LLM providers)
  - Connection errors (Ollama server drops, network timeout, incomplete response)
  - Timeout errors (Ollama hangs or is slow to respond)

Waits exponentially before retrying (1s, 2s, 4s, 8s, etc.) up to max_retries.
"""
from __future__ import annotations
import re
import time
from typing import Callable, TypeVar

from ..utils.logger import get_logger

log = get_logger("llm_retry")
T = TypeVar("T")


def llm_call_with_retry(fn: Callable[[], T], label: str = "LLM call", max_retries: int = 4) -> T:
    """
    Call fn() and retry on transient LLM errors: rate limits, connection drops,
    timeouts. Uses exponential backoff (1s, 2s, 4s, 8s).

    Args:
        fn            — zero-argument callable that invokes the LLM
        label         — description for log messages
        max_retries   — total attempts before re-raising (default 4)

    Raises:
        Original exception after max_retries attempts exhausted.
    """
    wait_base = 1  # start at 1s, double each retry (1s, 2s, 4s, 8s)

    for attempt in range(max_retries):
        try:
            return fn()
        except Exception as exc:
            err_str = str(exc)
            exc_type = type(exc).__name__

            # Check if this is a transient error worth retrying
            is_retryable = False
            retry_reason = None

            # Rate limit (hosted LLM providers)
            if "429" in err_str or "quota" in err_str.lower() or "rate" in err_str.lower():
                is_retryable = True
                retry_reason = "rate-limited"
                # Extract explicit wait from 429 message if available
                m = re.search(r"seconds:\s*(\d+)", err_str)
                wait = int(m.group(1)) + 5 if m else (wait_base * (2 ** attempt))
            # Connection errors (Ollama server unreachable, incomplete response, timeout)
            elif exc_type in (
                "RemoteProtocolError",  # httpx: peer closed connection without complete message
                "ConnectError",         # httpx: connection failed
                "ReadTimeout",          # httpx: response took too long
                "WriteTimeout",         # httpx: request send timeout
                "PoolTimeout",          # httpx: connection pool exhausted
                "ConnectionError",      # generic socket error
                "TimeoutError",         # generic timeout
                "OSError",              # socket: connection reset, etc.
            ):
                is_retryable = True
                retry_reason = f"{exc_type}"
                wait = wait_base * (2 ** attempt)
            # Also check error message for common connection-level strings
            elif any(
                kw in err_str.lower()
                for kw in [
                    "connection",
                    "timeout",
                    "reset",
                    "refused",
                    "unreachable",
                    "incomplete chunked read",
                    "peer closed",
                    "broken pipe",
                    "connection lost",
                ]
            ):
                is_retryable = True
                retry_reason = "connection error"
                wait = wait_base * (2 ** attempt)

            if is_retryable and attempt < max_retries - 1:
                log.warning(
                    "%s %s (attempt %d/%d); waiting %ds then retrying... (%s: %s)",
                    label,
                    retry_reason,
                    attempt + 1,
                    max_retries,
                    wait,
                    exc_type,
                    err_str[:80],
                )
                time.sleep(wait)
                continue

            # Not retryable or out of retries — re-raise with context
            if attempt > 0 and is_retryable:
                log.error(
                    "%s failed after %d attempts on %s (%s)",
                    label,
                    attempt + 1,
                    retry_reason,
                    exc_type,
                )
            raise

    # Should not reach here, but fail safely
    raise RuntimeError(f"{label} failed after {max_retries} attempts")
