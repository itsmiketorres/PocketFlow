"""
Multi-provider LLM utility with a pluggable provider registry.

Built-in providers:
  - "openai"    (default) → uses OPENAI_API_KEY
  - "anthropic"           → uses ANTHROPIC_API_KEY
  - "ollama"              → uses local Ollama (no key needed)
  - "gemini"              → uses GEMINI_API_KEY
  - "groq"                → uses GROQ_API_KEY (OpenAI-compatible)

Add your own with `register_provider()` — see README for a walkthrough.

Environment variables:
    LLM_PROVIDER   select which registered provider to use
    LLM_MODEL      override the provider's default model
    HA_VERBOSITY   0 (quiet) / 1 (normal) / 2 (debug — shows prompts, responses, timing)
"""

import os
import time

from utils.log import debug as _log_debug


def _dbg(msg: str) -> None:
    """Print an LLM debug line (visible at HA_VERBOSITY>=2)."""
    _log_debug("llm", msg)


# ---------------------------------------------------------------------------
# Provider registry
# ---------------------------------------------------------------------------

# Maps provider name → {"fn": callable(prompt, model) -> str,
#                        "default_model": str,
#                        "required_env": list[str]}
_PROVIDERS: dict[str, dict] = {}


def register_provider(
    name: str,
    fn,
    default_model: str,
    required_env: list[str] | None = None,
) -> None:
    """
    Register (or override) an LLM provider.

    Args:
        name: identifier used with LLM_PROVIDER (case-insensitive, whitespace stripped)
        fn: callable taking (prompt: str, model: str) → str. Should raise on
            any failure; the Node retry/fallback machinery will catch it.
        default_model: model id used when LLM_MODEL is unset
        required_env: list of env-var names that must be set for this provider
            to work. Validated at call time with a clear error message.

    Example — adding a custom Together AI provider::

        from utils.call_llm import register_provider

        def _call_together(prompt: str, model: str) -> str:
            from openai import OpenAI   # Together uses the OpenAI wire format
            client = OpenAI(
                api_key=os.environ["TOGETHER_API_KEY"],
                base_url="https://api.together.xyz/v1",
            )
            r = client.chat.completions.create(
                model=model, messages=[{"role": "user", "content": prompt}]
            )
            return r.choices[0].message.content

        register_provider(
            "together",
            _call_together,
            default_model="meta-llama/Llama-3-70b-chat-hf",
            required_env=["TOGETHER_API_KEY"],
        )
    """
    key = name.lower().strip()
    _PROVIDERS[key] = {
        "fn": fn,
        "default_model": default_model,
        "required_env": required_env or [],
    }
    _dbg(f"registered provider '{key}' (default model: {default_model})")


def list_providers() -> list[str]:
    """Return the names of all registered providers (sorted)."""
    return sorted(_PROVIDERS.keys())


# ---------------------------------------------------------------------------
# Built-in provider implementations
#
# Each takes (prompt, model) and returns the completion text.
# SDKs are imported lazily so users only need to install the one they use.
# All raise on failure — DO NOT swallow exceptions here; the Node layer
# handles retry/fallback and needs to see the real error.
# ---------------------------------------------------------------------------

def _call_openai(prompt: str, model: str) -> str:
    from openai import OpenAI

    client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.1,
    )
    return response.choices[0].message.content


def _call_anthropic(prompt: str, model: str) -> str:
    from anthropic import Anthropic

    client = Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
    response = client.messages.create(
        model=model,
        max_tokens=1024,
        messages=[{"role": "user", "content": prompt}],
    )
    return response.content[0].text


def _call_ollama(prompt: str, model: str) -> str:
    import requests

    host = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
    response = requests.post(
        f"{host}/api/chat",
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
        },
        timeout=120,
    )
    response.raise_for_status()
    return response.json()["message"]["content"]


def _call_gemini(prompt: str, model: str) -> str:
    import google.generativeai as genai

    genai.configure(api_key=os.environ.get("GEMINI_API_KEY"))
    gmodel = genai.GenerativeModel(model)
    response = gmodel.generate_content(prompt)
    return response.text


def _call_groq(prompt: str, model: str) -> str:
    # Groq exposes an OpenAI-compatible endpoint — we reuse the OpenAI SDK
    # by pointing it at the Groq base URL. This is also a template for any
    # other OpenAI-compatible host (Together, Fireworks, vLLM, ...).
    from openai import OpenAI

    client = OpenAI(
        api_key=os.environ.get("GROQ_API_KEY"),
        base_url="https://api.groq.com/openai/v1",
    )
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.1,
    )
    return response.choices[0].message.content


# Populate the registry with built-ins
register_provider("openai", _call_openai,
                  default_model="gpt-4o",
                  required_env=["OPENAI_API_KEY"])
register_provider("anthropic", _call_anthropic,
                  default_model="claude-3-5-sonnet-20241022",
                  required_env=["ANTHROPIC_API_KEY"])
register_provider("ollama", _call_ollama,
                  default_model="llama3.1",
                  required_env=[])  # local, no key needed
register_provider("gemini", _call_gemini,
                  default_model="gemini-1.5-flash",
                  required_env=["GEMINI_API_KEY"])
register_provider("groq", _call_groq,
                  default_model="llama-3.1-70b-versatile",
                  required_env=["GROQ_API_KEY"])


# ---------------------------------------------------------------------------
# Active-provider resolution
# ---------------------------------------------------------------------------

def _active_provider_name() -> str:
    return os.environ.get("LLM_PROVIDER", "openai").lower().strip()


def _resolve_provider() -> tuple[str, dict]:
    """
    Look up the active provider in the registry.

    Raises:
        ValueError: provider name not registered, with the list of valid
        options embedded in the message so the user can self-correct.
    """
    name = _active_provider_name()
    entry = _PROVIDERS.get(name)
    if entry is None:
        raise ValueError(
            f"Unsupported LLM_PROVIDER '{name}'.\n"
            f"  Registered providers: {', '.join(list_providers())}\n"
            f"  Either set LLM_PROVIDER to one of these, or call "
            f"register_provider() before call_llm()."
        )
    return name, entry


def _get_model(entry: dict) -> str:
    return os.environ.get("LLM_MODEL", entry["default_model"])


def _validate_env(name: str, entry: dict) -> None:
    """
    Check that all required environment variables are set and non-empty.

    Producing a clear, actionable error here (before the SDK call) avoids
    confusing downstream messages like "401 Unauthorized" or
    "NoneType has no attribute ...".
    """
    missing = [v for v in entry["required_env"] if not os.environ.get(v)]
    if missing:
        raise ValueError(
            f"Provider '{name}' needs these environment variable(s): "
            f"{', '.join(missing)}.\n"
            f"  Set them in your shell or .env file, then retry."
        )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def call_llm(prompt: str) -> str:
    """
    Call the configured LLM provider with a text prompt.

    The exception that reaches the caller always carries enough context
    to debug without re-running:
      - which provider/model was selected
      - how long the attempt took
      - the prompt size
      - the original underlying exception (chained via `from`)

    Enable `LLM_DEBUG=1` to see the full prompt and raw response.
    """
    name, entry = _resolve_provider()
    _validate_env(name, entry)
    model = _get_model(entry)

    _dbg(f"provider={name} model={model} prompt_len={len(prompt)}")
    _dbg(f"prompt >>>\n{prompt}\n<<<")

    start = time.monotonic()
    try:
        result = entry["fn"](prompt, model)
    except ImportError as e:
        elapsed = time.monotonic() - start
        # Map a missing SDK to a direct install instruction.
        pkg = str(e).split("'")[1] if "'" in str(e) else str(e)
        raise RuntimeError(
            f"[{name}/{model}] Missing dependency after {elapsed:.2f}s: "
            f"the '{pkg}' package is not installed.\n"
            f"  Fix: pip install {pkg}"
        ) from e
    except Exception as e:
        elapsed = time.monotonic() - start
        # Re-raise with rich context so the Node fallback logs are useful.
        raise RuntimeError(
            f"[{name}/{model}] LLM call failed after {elapsed:.2f}s "
            f"(prompt_len={len(prompt)}): "
            f"{type(e).__name__}: {e}"
        ) from e

    elapsed = time.monotonic() - start
    _dbg(f"completed in {elapsed:.2f}s, response_len={len(result)}")
    _dbg(f"response >>>\n{result}\n<<<")
    return result


def get_provider_info() -> str:
    """Return a human-readable description of the active provider + model."""
    name = _active_provider_name()
    entry = _PROVIDERS.get(name)
    if entry is None:
        return f"{name} (unregistered!)"
    return f"{name} / {_get_model(entry)}"


# ---------------------------------------------------------------------------
# Standalone smoke test — run directly to verify your provider config:
#   LLM_PROVIDER=ollama python utils/call_llm.py
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    from utils.log import VERBOSITY, level_label
    print(f"Registered providers: {', '.join(list_providers())}")
    print(f"Active provider:      {get_provider_info()}")
    print(f"Verbosity:            {VERBOSITY} ({level_label()})")
    print("---")
    print(call_llm("In one short sentence, describe what a smart home is."))
