"""One-shot text for AURON's helper tools: ``chat(prompt, system)``.

The provider chain in core/providers answers, in the order set in Settings. The
live conversation does not use this.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as TooSlow

_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="auron-text")


def chat(prompt: str, system: str | None = None, timeout: int = 120) -> str:
    """The answer to ``prompt``. Raises RuntimeError when no provider gave one."""
    from core.providers import AI

    job = _pool.submit(AI.generate, prompt, system=system or "", max_tokens=4000)
    try:
        answer = str(job.result(timeout) or "").strip()
    except TooSlow:
        job.cancel()
        raise RuntimeError(f"No AI provider answered within {timeout} seconds.") from None
    except Exception as error:
        raise RuntimeError(f"No AI provider answered: {error}") from error
    if not answer or answer.startswith("[AI error"):
        raise RuntimeError("No AI provider answered. Check the keys in Settings > AI providers.")
    return answer
