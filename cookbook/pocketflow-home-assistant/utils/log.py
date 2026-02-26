"""
Centralized verbosity control for the Home Assistant agent.

A single env var HA_VERBOSITY controls ALL output across every module:

    0  (quiet)   – only the final result; no per-node trace, no debug.
    1  (normal)  – per-node trace lines ([NodeName] …), retries, routing.
                   This is the default and matches what most users want.
    2  (debug)   – everything from level 1, PLUS full LLM prompts/responses
                   and every HA REST request/response with timing.

The old LLM_DEBUG / HA_DEBUG flags are still honoured: if either is set to
a truthy value the effective level is raised to 2 so existing .env files
keep working.
"""

import os

# ---------------------------------------------------------------------------
# Resolve effective level once at import time
# ---------------------------------------------------------------------------

def _resolve_level() -> int:
    explicit = os.environ.get("HA_VERBOSITY", "").strip()
    if explicit.isdigit():
        return max(0, min(2, int(explicit)))

    # Back-compat: honour the old per-module flags
    _truthy = ("1", "true", "yes")
    if (os.environ.get("LLM_DEBUG", "").strip().lower() in _truthy
            or os.environ.get("HA_DEBUG", "").strip().lower() in _truthy):
        return 2

    return 1  # default


VERBOSITY: int = _resolve_level()
"""Current verbosity level (0 = quiet, 1 = normal, 2 = debug)."""


# ---------------------------------------------------------------------------
# Logging helpers
# ---------------------------------------------------------------------------

def trace(node: str, msg: str) -> None:
    """
    Print a per-node trace line.  Visible at level >= 1.

    Usage in nodes:
        trace("GetHomeState", "fetching entities …")
    """
    if VERBOSITY >= 1:
        print(f"  [{node}] {msg}")


def debug(tag: str, msg: str) -> None:
    """
    Print a wire-level debug line.  Visible at level >= 2.

    Usage in utilities:
        debug("llm", f"provider={name} model={model}")
        debug("ha",  f"→ GET /api/states")
    """
    if VERBOSITY >= 2:
        print(f"  [{tag}] {msg}")


def level_label() -> str:
    """Human-readable label for the current verbosity level."""
    return {0: "quiet", 1: "normal", 2: "debug"}[VERBOSITY]
