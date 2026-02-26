"""
CLI entry point for the Home Assistant automation agent.

Usage:
    python main.py "turn off all the lights in the living room"
    python main.py "set the thermostat to 21 degrees"
    python main.py                      # uses built-in default request

Configuration (environment variables):
    HA_URL             Home Assistant URL (default: http://homeassistant.local:8123)
    HA_TOKEN           Long-Lived Access Token (required)
    LLM_PROVIDER       One of: openai, anthropic, ollama, gemini, groq,
                       or any custom provider you've registered (default: openai)
    LLM_MODEL          Override the default model for the chosen provider
    OPENAI_API_KEY     Required if LLM_PROVIDER=openai (or groq, which reuses the SDK)
    ANTHROPIC_API_KEY  Required if LLM_PROVIDER=anthropic
    GEMINI_API_KEY     Required if LLM_PROVIDER=gemini
    GROQ_API_KEY       Required if LLM_PROVIDER=groq
    OLLAMA_HOST        Ollama URL (default: http://localhost:11434)

Verbosity:
    HA_VERBOSITY=0     Quiet — only the final result.
    HA_VERBOSITY=1     Normal (default) — per-node traces and routing decisions.
    HA_VERBOSITY=2     Debug — everything in level 1, plus full LLM prompts/
                       responses and every HA REST request/response.

    Legacy: LLM_DEBUG=1 or HA_DEBUG=1 still work and force level 2.
"""

import os
import sys

from flow import create_home_automation_flow
from utils.call_llm import get_provider_info, list_providers
from utils.log import VERBOSITY, level_label


def main() -> int:
    # Parse the user request from argv (everything after the script name).
    if len(sys.argv) > 1:
        request = " ".join(sys.argv[1:])
    else:
        request = "turn off all the lights"

    print("🏠 Home Assistant Agent")
    print(f"   LLM provider:   {get_provider_info()}")
    print(f"   Available:      {', '.join(list_providers())}")
    print(f"   HA URL:         {os.environ.get('HA_URL', 'http://homeassistant.local:8123')}")
    print(f"   Verbosity:      {VERBOSITY} ({level_label()})  "
          f"(set HA_VERBOSITY=0/1/2)")
    print(f"   Request:        {request}")
    print("─" * 60)

    shared = {
        "user_request": request,
        "history": [],
        "iteration": 0,
    }

    flow = create_home_automation_flow()
    flow.run(shared)

    print("─" * 60)
    print("\n📣 Result:\n")
    print(shared.get("response", "(no response generated)"))

    # Exit non-zero if we never managed to reach Home Assistant at all.
    return 1 if shared.get("error") else 0


if __name__ == "__main__":
    sys.exit(main())
