# PocketFlow · Home Assistant Automation Agent

A natural-language home automation agent built on **PocketFlow** that talks to your [Home Assistant](https://www.home-assistant.io/) instance via its REST API. Ask it to turn things on or off, adjust the thermostat, close the blinds — it will inspect the current state of your home, plan the necessary service calls, execute them one at a time, and tell you what it did.

---

## Features

- **Agentic loop** – fetches live entity state, decides the next action, executes it, then re-evaluates until the request is satisfied.
- **Pluggable multi-provider LLM** – five built-in providers (**OpenAI**, **Anthropic**, **Ollama**, **Gemini**, **Groq**) plus a one-function `register_provider()` API for adding your own. Switch with a single env var.
- **Four-layer error handling** – pre-flight validation, node-level retries, `exec_fallback` degradation, and a flow-level safety net. The agent never crashes.
- **Unified verbosity control** – a single `HA_VERBOSITY` env var (0/1/2) controls all output across every module.
- **Safety rails** – entity-id validation, domain allow-listing (no locks or alarm panels), and a hard iteration cap to prevent runaway loops.

---

## How a request flows through the system

```
  User: "turn off the kitchen lights"
     │
     ▼
┌──────────────────────────────────────────────────────────────────────┐
│  main.py                                                             │
│  Parse CLI args, print banner, create shared state                   │
│     │                                                                │
│     ▼                                                                │
│  HomeAutomationFlow.run(shared)                                      │
│  ┌────────────────────────────────────────────────────────────────┐  │
│  │ Flow.prep()                                                    │  │
│  │   • validate HA_TOKEN, HA_URL, LLM_PROVIDER                   │  │
│  │   • record start time, log preflight warnings                  │  │
│  ├────────────────────────────────────────────────────────────────┤  │
│  │ Flow._orch()  ← wrapped in try/except safety net               │  │
│  │                                                                │  │
│  │   ┌──────────────┐                                             │  │
│  │   │ GetHomeState │  GET /api/states → filter → format          │  │
│  │   └──────┬───────┘                                             │  │
│  │          │ "decide"                                            │  │
│  │          ▼                                                     │  │
│  │   ┌──────────────┐                                             │  │
│  │   │ DecideAction │  LLM prompt → parse YAML → validate         │  │
│  │   └──┬───────┬───┘                                             │  │
│  │      │       │ "respond"     ┌─────────┐                       │  │
│  │      │       └──────────────►│ Respond │──► shared["response"] │  │
│  │      │ "action"              └─────────┘                       │  │
│  │      ▼                                                         │  │
│  │   ┌───────────────┐                                            │  │
│  │   │ ExecuteAction │  POST /api/services/… → refresh state      │  │
│  │   └──────┬────────┘                                            │  │
│  │          │ "decide"                                            │  │
│  │          └──► back to DecideAction (loop)                      │  │
│  │                                                                │  │
│  ├────────────────────────────────────────────────────────────────┤  │
│  │ Flow.post()                                                    │  │
│  │   • log elapsed time, iteration count, OK/ERROR status         │  │
│  └────────────────────────────────────────────────────────────────┘  │
│     │                                                                │
│     ▼                                                                │
│  Print final result, exit 0 (success) or 1 (error)                  │
└──────────────────────────────────────────────────────────────────────┘
```

---

## Agent wiring (PocketFlow graph)

```mermaid
flowchart TD
    subgraph HomeAutomationFlow
        direction TB
        P["prep()\nPre-flight validation"]
        P --> GS

        GS["GetHomeState\n3× retry, 2s backoff"]
        DA["DecideAction\n3× retry, 1s backoff"]
        EA["ExecuteAction\n2× retry, 1s backoff"]
        R["Respond\nno retries"]

        GS -- "decide\n(entities fetched)" --> DA
        GS -- "respond\n(HA unreachable)" --> R
        DA -- "action\n(service call needed)" --> EA
        DA -- "respond\n(done or fallback)" --> R
        EA -- "decide\n(re-evaluate)" --> DA

        R --> POST["post()\nTiming + status log"]
    end

    style P fill:#e8f5e9
    style POST fill:#e8f5e9
    style GS fill:#bbdefb
    style DA fill:#bbdefb
    style EA fill:#bbdefb
    style R fill:#fff9c4
```

### Happy path

```
GetHomeState ──decide──► DecideAction ──action──► ExecuteAction ──decide──►
     │                        │                                      │
     │                   (LLM says "done")                    (loop back)
     │                        │
     │                   ──respond──► Respond
     │
     └── (start)
```

### Failure paths

```
GetHomeState ──respond──► Respond              HA unreachable after 3 retries
DecideAction ──respond──► Respond              LLM retries exhausted (fallback)
ExecuteAction ──decide──► DecideAction          Service call failed; error logged
                                                in history so LLM can adapt
HomeAutomationFlow._orch() catch-all ──►        Unexpected error → readable
                            shared["response"]  response with partial history
```

| Node | Retry policy | Fallback behaviour |
|---|---|---|
| **GetHomeState** | 3×, 2s wait | Record error → route to `Respond` |
| **DecideAction** | 3×, 1s wait | Give up with diagnostic message → route to `Respond` |
| **ExecuteAction** | 2×, 1s wait | Log failure in history → route back to `DecideAction` |
| **Respond** | none | n/a – pure formatting, no external calls |
| **HomeAutomationFlow** | n/a (flow-level) | Catch-all net → write `shared["response"]` with partial history |

---

## Setup

### 1. Install

```bash
pip install -r requirements.txt
```

> **Note:** provider SDKs are imported lazily — only install the one you plan to use. `openai` and `anthropic` are in `requirements.txt` by default; uncomment `google-generativeai` if you want Gemini. Ollama uses plain `requests` (already included).

### 2. Get a Home Assistant Long-Lived Access Token

In Home Assistant: **Profile → Security → Long-Lived Access Tokens → Create Token**.

### 3. Configure

```bash
cp .env.example .env
# then edit .env with your values
```

Or export directly:

```bash
export HA_URL="http://homeassistant.local:8123"
export HA_TOKEN="eyJhbGciOi..."
export LLM_PROVIDER="openai"
export OPENAI_API_KEY="sk-..."
```

### Built-in providers

| `LLM_PROVIDER` | Default model | Override with | Auth env var | Extra install |
|---|---|---|---|---|
| `openai` | `gpt-4o` | `LLM_MODEL` | `OPENAI_API_KEY` | `openai` |
| `anthropic` | `claude-3-5-sonnet-20241022` | `LLM_MODEL` | `ANTHROPIC_API_KEY` | `anthropic` |
| `ollama` | `llama3.1` | `LLM_MODEL` | none (`OLLAMA_HOST` optional) | none |
| `gemini` | `gemini-1.5-flash` | `LLM_MODEL` | `GEMINI_API_KEY` | `google-generativeai` |
| `groq` | `llama-3.1-70b-versatile` | `LLM_MODEL` | `GROQ_API_KEY` | `openai`¹ |

¹ Groq exposes an OpenAI-compatible endpoint, so it reuses the `openai` SDK pointed at `api.groq.com`.

---

## Run

```bash
python main.py "turn off all the lights in the kitchen"
```

Example session at the default verbosity (`HA_VERBOSITY=1`):

```text
🏠 Home Assistant Agent
   LLM provider:   openai / gpt-4o
   Available:      anthropic, gemini, groq, ollama, openai
   HA URL:         http://homeassistant.local:8123
   Verbosity:      1 (normal)  (set HA_VERBOSITY=0/1/2)
   Request:        turn off all the lights in the kitchen
────────────────────────────────────────────────────────────
  [Flow] starting home automation flow
  [GetHomeState] fetching entity states from Home Assistant …
  [GetHomeState] found 23 entities → routing to [DecideAction]
  [DecideAction] iteration 1/5 — asking LLM what to do next …
  [DecideAction] 💭 Kitchen ceiling and counter strip are both on.
  [DecideAction] decided: light.turn_off on light.kitchen_ceiling → routing to [ExecuteAction]
  [ExecuteAction] calling light.turn_off on light.kitchen_ceiling …
  [ExecuteAction] ✅ light.turn_off → light.kitchen_ceiling
  [ExecuteAction] refreshed state (23 entities) → routing back to [DecideAction]
  [DecideAction] iteration 2/5 — asking LLM what to do next …
  [DecideAction] 💭 One more kitchen light remains.
  [DecideAction] decided: light.turn_off on light.kitchen_counter → routing to [ExecuteAction]
  [ExecuteAction] calling light.turn_off on light.kitchen_counter …
  [ExecuteAction] ✅ light.turn_off → light.kitchen_counter
  [ExecuteAction] refreshed state (23 entities) → routing back to [DecideAction]
  [DecideAction] iteration 3/5 — asking LLM what to do next …
  [DecideAction] nothing more to do → routing to [Respond]
  [Respond] building final response …
  [Respond] done — flow complete
  [Flow] completed in 4.82s — status=OK, iterations=3, actions=2
────────────────────────────────────────────────────────────

📣 Result:

All kitchen lights are now off.

Actions taken:
  • SUCCESS: light.turn_off → light.kitchen_ceiling
  • SUCCESS: light.turn_off → light.kitchen_counter
```

### Other example requests

```bash
python main.py "set the living room thermostat to 21 degrees"
python main.py "close all the blinds"
python main.py "start the movie night scene"
python main.py "is the garage door closed?"
```

---

## Verbosity control

A single env var controls all output across every module:

| `HA_VERBOSITY` | Label | What you see |
|---|---|---|
| `0` | quiet | Only the startup banner and the final result. |
| `1` | normal | (default) `[NodeName]` trace lines showing every node entry, retry, routing decision, and the `[Flow]` timing summary. |
| `2` | debug | Everything in level 1, **plus** `[llm]` lines (full prompts, raw responses, timing) and `[ha]` lines (HTTP method, path, status, body, timing). |

```bash
# Quiet mode — just the result
HA_VERBOSITY=0 python main.py "turn on the porch light"

# Debug mode — see everything
HA_VERBOSITY=2 python main.py "turn on the porch light"
```

**Back-compat:** the legacy `LLM_DEBUG=1` and `HA_DEBUG=1` flags still work — if either is set, the effective level is raised to 2.

### Debug output sample (`HA_VERBOSITY=2`)

```text
  [Flow] starting home automation flow
  [flow] pre-flight: LLM provider 'openai' validated (model=gpt-4o)
  [flow] node wiring:
  [flow]   GetHomeState -decide-> DecideAction
  [flow]   GetHomeState -respond-> Respond  (HA unreachable)
  [flow]   DecideAction -action-> ExecuteAction
  [flow]   DecideAction -respond-> Respond  (done / fallback)
  [flow]   ExecuteAction -decide-> DecideAction  (re-evaluate)
  [GetHomeState] fetching entity states from Home Assistant …
  [ha] → GET /api/states
  [ha] ← 200 in 0.08s (45231 bytes)
  [ha] filtered 187 raw entities → 23 in allowed domains
  [GetHomeState] found 23 entities → routing to [DecideAction]
  [DecideAction] iteration 1/5 — asking LLM what to do next …
  [llm] provider=openai model=gpt-4o prompt_len=842
  [llm] prompt >>>
  You are a helpful home-automation assistant …
  <<<
  [llm] completed in 1.34s, response_len=156
  [llm] response >>>
  ```yaml
  thinking: The porch light is off. Turning it on.
  decision: action
  …
  <<<
```

---

## Error-handling architecture

The agent uses **four complementary layers** to ensure it never crashes:

```
┌──────────────────────────────────────────────────────────────┐
│  Layer 4: HomeAutomationFlow._orch() catch-all               │
│  Catches any exception that escapes all node handling.        │
│  Writes shared["response"] with partial-progress summary.     │
│  ┌────────────────────────────────────────────────────────┐  │
│  │  Layer 3: Flow-level routing branches                  │  │
│  │  GetHomeState -"respond"-> Respond (HA unreachable)    │  │
│  │  DecideAction -"respond"-> Respond (LLM gave up)       │  │
│  │  ExecuteAction -"decide"-> DecideAction (failure in     │  │
│  │                            history, LLM can adapt)     │  │
│  │  ┌──────────────────────────────────────────────────┐  │  │
│  │  │  Layer 2: exec_fallback() per node               │  │  │
│  │  │  Returns sentinel result instead of crashing.    │  │  │
│  │  │  post() routes to error branch or logs failure.  │  │  │
│  │  │  ┌────────────────────────────────────────────┐  │  │  │
│  │  │  │  Layer 1: Node(max_retries=N, wait=S)     │  │  │  │
│  │  │  │  PocketFlow re-runs exec() on exception.  │  │  │  │
│  │  │  │  Transient failures heal silently.         │  │  │  │
│  │  │  └────────────────────────────────────────────┘  │  │  │
│  │  └──────────────────────────────────────────────────┘  │  │
│  └────────────────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────────┘
```

Plus **Layer 0: Pre-flight validation** in `HomeAutomationFlow.prep()` — checks `HA_TOKEN`, `HA_URL` scheme, and LLM provider config *before* any node runs. Warns early but doesn't abort; the nodes handle the actual failures with retry/fallback.

### Layer-by-layer detail

**Layer 1 — Node retries:**

```python
class GetHomeState(Node):
    def __init__(self):
        super().__init__(max_retries=3, wait=2)

    def exec(self, _):
        if self.cur_retry > 0:
            trace("GetHomeState", f"retry {self.cur_retry + 1}/{self.max_retries}")
        return get_states()
```

**Layer 2 — `exec_fallback`:**

```python
def exec_fallback(self, prep_res, exc):
    trace("ExecuteAction", f"⚠ giving up — {type(exc).__name__}: {exc}")
    return {"ok": False, "error": f"{type(exc).__name__}: {exc}", ...}
```

**Layer 3 — Routing branches:**

```python
get_state - "respond" >> respond  # short-circuit on total HA failure
decide - "respond" >> respond     # LLM fallback or "done"
execute - "decide" >> decide      # failure logged, LLM re-evaluates
```

**Layer 4 — Flow catch-all:**

```python
class HomeAutomationFlow(Flow):
    def _orch(self, shared, params=None):
        try:
            return super()._orch(shared, params)
        except Exception as exc:
            shared["response"] = f"Unexpected error: {exc}\n..."
            return None
```

---

## Adding a custom LLM provider

The provider registry is open — you can plug in any backend without touching the rest of the code. Three things are needed:

1. A **call function** with signature `(prompt: str, model: str) -> str`.
   - Import the SDK **inside** the function (lazy) so it's only needed when this provider is selected.
   - **Raise on failure** — don't swallow exceptions. The Node layer handles retry and fallback; it needs the real error.
2. A **default model** id.
3. An optional **list of required env vars** — these are validated *before* the SDK is called so you get a clear message instead of a cryptic `401`.

### Example: Together AI

```python
# Put this at the top of main.py (before the flow runs) or in your own module.
import os
from utils.call_llm import register_provider

def _call_together(prompt: str, model: str) -> str:
    from openai import OpenAI              # Together uses the OpenAI wire format
    client = OpenAI(
        api_key=os.environ["TOGETHER_API_KEY"],
        base_url="https://api.together.xyz/v1",
    )
    r = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
    )
    return r.choices[0].message.content

register_provider(
    name="together",
    fn=_call_together,
    default_model="meta-llama/Llama-3-70b-chat-hf",
    required_env=["TOGETHER_API_KEY"],
)
```

Then select it:

```bash
export LLM_PROVIDER=together
export TOGETHER_API_KEY=your-key-here
python main.py "dim the bedroom lights"
```

### Example: local vLLM server (or any OpenAI-compatible endpoint)

```python
def _call_vllm(prompt: str, model: str) -> str:
    from openai import OpenAI
    client = OpenAI(
        api_key="not-needed",                        # vLLM ignores it
        base_url=os.environ.get("VLLM_URL", "http://localhost:8000/v1"),
    )
    r = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
    )
    return r.choices[0].message.content

register_provider("vllm", _call_vllm, default_model="mistralai/Mistral-7B-Instruct-v0.2")
```

### Overriding a built-in

`register_provider()` replaces any existing entry with the same name — handy if you want to tweak a built-in (e.g. change `temperature`, add a system prompt, point at a proxy):

```python
def _my_openai(prompt: str, model: str) -> str:
    from openai import OpenAI
    client = OpenAI()
    r = client.chat.completions.create(
        model=model,
        temperature=0.7,                                   # ← bumped
        messages=[
            {"role": "system", "content": "Be very terse."},  # ← added
            {"role": "user", "content": prompt},
        ],
    )
    return r.choices[0].message.content

register_provider("openai", _my_openai, default_model="gpt-4o-mini",
                  required_env=["OPENAI_API_KEY"])
```

---

## Standalone smoke tests

Both utilities are directly runnable for out-of-flow testing:

```bash
# Verify your LLM provider config works (no HA needed)
LLM_PROVIDER=ollama python utils/call_llm.py

# Verify HA connectivity and see what entities the agent will use
HA_VERBOSITY=2 python utils/home_assistant.py
```

---

## File layout

```
pocketflow-home-assistant/
├── main.py              CLI entry point, banner, exit code
├── flow.py              HomeAutomationFlow subclass + node wiring
├── nodes.py             GetHomeState · DecideAction · ExecuteAction · Respond
├── utils/
│   ├── __init__.py
│   ├── log.py           HA_VERBOSITY control (trace / debug / level_label)
│   ├── call_llm.py      Provider registry + 5 built-ins + LLM debug tracing
│   └── home_assistant.py  REST wrapper + HA debug tracing + domain filter
├── requirements.txt
├── .env.example
└── README.md
```

---

## Extending

**Allow more entity domains** – edit `_RELEVANT_DOMAINS` in `utils/home_assistant.py`. Be cautious about adding `lock` or `alarm_control_panel`.

**Change the iteration cap** – adjust `_MAX_ITERATIONS` in `nodes.py`.

**Change retry counts / backoff** – edit the `Node.__init__(max_retries=N, wait=S)` calls in each node class.
