"""
PocketFlow nodes for the Home Assistant automation agent.

Flow overview:

    GetHomeState  →  DecideAction  →  ExecuteAction  →  (back to DecideAction)
                          │
                          └──────────→  Respond  (terminal)

The agent loops: it inspects the current state of the home, decides what
(if anything) needs changing, executes one service call, and re-evaluates.
When no further action is needed it produces a natural-language summary
and the flow ends.

Every node prints a one-line trace on entry so you can watch the flow
step through its decision loop in real time. Retry attempts and fallbacks
are also printed with a distinctive prefix so failures are obvious.

Verbosity is controlled by HA_VERBOSITY (0/1/2). See utils/log.py.
"""

import yaml
from pocketflow import Node

from utils.call_llm import call_llm
from utils.home_assistant import (
    HomeAssistantError,
    call_service,
    format_states_for_llm,
    get_states,
)
from utils.log import trace

# Hard cap on agent iterations. Prevents runaway loops if the LLM keeps
# insisting more work is needed.
_MAX_ITERATIONS = 5


# ---------------------------------------------------------------------------
# 1. Fetch current home state
# ---------------------------------------------------------------------------

class GetHomeState(Node):
    """
    Query Home Assistant for the current state of all relevant entities
    and store a compact textual snapshot in shared state.

    Error handling:
      - Retries 3× with a 2-second backoff (network hiccups, HA restarting).
      - Each retry attempt is announced so the user knows we haven't hung.
      - On final failure, `exec_fallback` records the error and lets the
        flow proceed so the Respond node can surface a helpful message.
    """

    def __init__(self):
        super().__init__(max_retries=3, wait=2)

    def prep(self, shared):
        trace("GetHomeState", "fetching entity states from Home Assistant …")
        return None

    def exec(self, _):
        # cur_retry is set by the Node base class during the retry loop.
        if self.cur_retry > 0:
            trace("GetHomeState",
                   f"retry {self.cur_retry + 1}/{self.max_retries}")
        entities = get_states()
        return {
            "entities": entities,
            "snapshot": format_states_for_llm(entities),
        }

    def exec_fallback(self, prep_res, exc):
        # After all retries exhausted, don't crash the flow.
        # Return a sentinel result so downstream nodes can short-circuit.
        trace("GetHomeState",
               f"⚠ giving up after {self.max_retries} attempts — "
               f"{type(exc).__name__}: {exc}")
        return {
            "entities": [],
            "snapshot": "",
            "error": f"{type(exc).__name__}: {exc}",
        }

    def post(self, shared, prep_res, exec_res):
        shared["entities"] = exec_res["entities"]
        shared["state_snapshot"] = exec_res["snapshot"]

        # If the fetch failed entirely, skip straight to responding.
        if exec_res.get("error"):
            shared["error"] = exec_res["error"]
            trace("GetHomeState",
                   "→ routing to [Respond] (Home Assistant unreachable)")
            return "respond"

        trace("GetHomeState",
               f"found {len(exec_res['entities'])} entities "
               f"→ routing to [DecideAction]")
        return "decide"


# ---------------------------------------------------------------------------
# 2. Decide what action (if any) to take next
# ---------------------------------------------------------------------------

_DECIDE_PROMPT = """You are a helpful home-automation assistant controlling a \
Home Assistant instance.

## User request
{request}

## Current home state
{snapshot}

## Actions already performed this session
{history}

## Your task
Decide whether another service call is needed to satisfy the user's request.
Think step by step, then respond in **YAML** inside a fenced block.

If an action is needed:
```yaml
thinking: <brief reasoning>
decision: action
domain: <e.g. light, switch, climate, cover, fan, scene, media_player>
service: <e.g. turn_on, turn_off, toggle, set_temperature, set_cover_position>
entity_id: <exact entity id from the state list above>
service_data:  # optional — omit or use {{}} if no extra parameters needed
  brightness: 200
```

If the request is fully satisfied (or cannot be satisfied):
```yaml
thinking: <brief reasoning>
decision: done
summary: <one-sentence natural-language summary of what was accomplished>
```

Rules:
- Only use entity_ids that appear in the state list above.
- Perform **one** action at a time. You will be called again after it runs.
- If the state already matches the request, choose `done`.
"""


def _parse_yaml_response(raw: str) -> dict:
    """
    Extract and parse the YAML block from an LLM response.

    Raises ValueError with the raw response embedded in the message so you
    can see exactly what the model returned when debugging.
    """
    # Try fenced ```yaml block first, fall back to bare fence, then whole.
    if "```yaml" in raw:
        yaml_str = raw.split("```yaml", 1)[1].split("```", 1)[0]
    elif "```" in raw:
        yaml_str = raw.split("```", 1)[1].split("```", 1)[0]
    else:
        yaml_str = raw

    try:
        data = yaml.safe_load(yaml_str)
    except yaml.YAMLError as e:
        raise ValueError(
            f"LLM returned malformed YAML — {e}\n"
            f"--- raw response ---\n{raw}\n--- end ---"
        )

    if not isinstance(data, dict):
        raise ValueError(
            f"Expected YAML mapping, got {type(data).__name__}\n"
            f"--- raw response ---\n{raw}\n--- end ---"
        )

    if "decision" not in data:
        raise ValueError(
            f"YAML response missing required 'decision' field\n"
            f"--- parsed ---\n{data}\n--- end ---"
        )

    return data


class DecideAction(Node):
    """
    Ask the LLM to decide the next step.

    Returns one of two actions to route the flow:
      - "action"  → ExecuteAction node
      - "respond" → Respond node (terminal)

    Error handling:
      - Retries 3× if the LLM response is malformed (bad YAML, missing
        keys, hallucinated entity). Each retry is announced.
      - Validates the chosen entity_id actually exists before handing off.
      - Enforces a hard iteration cap to prevent infinite loops.
      - Fallback records the problem and routes to Respond with a
        diagnostic summary.
    """

    def __init__(self):
        super().__init__(max_retries=3, wait=1)

    def prep(self, shared):
        iteration = shared.get("iteration", 0)
        trace("DecideAction",
               f"iteration {iteration + 1}/{_MAX_ITERATIONS} — "
               f"asking LLM what to do next …")
        return {
            "request": shared["user_request"],
            "snapshot": shared.get("state_snapshot", "(unavailable)"),
            "history": shared.get("history", []),
            "entity_ids": {e["entity_id"] for e in shared.get("entities", [])},
            "iteration": iteration,
        }

    def exec(self, ctx):
        # Guard: iteration cap. Returned (not raised) because this is a
        # policy decision, not a transient error worth retrying.
        if ctx["iteration"] >= _MAX_ITERATIONS:
            trace("DecideAction",
                   f"⚠ hit iteration cap ({_MAX_ITERATIONS}) — forcing done")
            return {
                "decision": "done",
                "summary": (
                    f"Stopped after {_MAX_ITERATIONS} actions to avoid "
                    f"looping. Partial progress: "
                    f"{'; '.join(ctx['history']) or 'none'}."
                ),
            }

        if self.cur_retry > 0:
            trace("DecideAction",
                   f"retry {self.cur_retry + 1}/{self.max_retries} "
                   f"(previous response was invalid)")

        history_str = (
            "\n".join(f"- {h}" for h in ctx["history"])
            if ctx["history"] else "(none yet)"
        )

        prompt = _DECIDE_PROMPT.format(
            request=ctx["request"],
            snapshot=ctx["snapshot"],
            history=history_str,
        )
        raw = call_llm(prompt)
        decision = _parse_yaml_response(raw)

        # Validate an "action" decision before returning it. Raising here
        # triggers a retry — the LLM gets another chance to produce a
        # well-formed answer.
        if decision.get("decision") == "action":
            entity_id = decision.get("entity_id")
            if not entity_id:
                raise ValueError(
                    "Action decision missing 'entity_id'. "
                    f"Got fields: {list(decision.keys())}"
                )
            if entity_id not in ctx["entity_ids"]:
                # Include a small sample of real IDs so the error log
                # shows what *was* available.
                sample = list(ctx["entity_ids"])[:5]
                raise ValueError(
                    f"LLM chose entity '{entity_id}' which is not in the "
                    f"home state. Valid examples: {sample}"
                )
            if not decision.get("domain") or not decision.get("service"):
                raise ValueError(
                    f"Action decision missing 'domain' or 'service'. "
                    f"Got fields: {list(decision.keys())}"
                )

        return decision

    def exec_fallback(self, prep_res, exc):
        trace("DecideAction",
               f"⚠ giving up after {self.max_retries} attempts — "
               f"{type(exc).__name__}: {exc}")
        return {
            "decision": "done",
            "summary": (
                "I wasn't able to plan a reliable action for this request. "
                f"Last error: {type(exc).__name__}: {exc}"
            ),
        }

    def post(self, shared, prep_res, exec_res):
        shared["iteration"] = prep_res["iteration"] + 1

        if exec_res["decision"] == "action":
            shared["pending_action"] = {
                "domain": exec_res["domain"],
                "service": exec_res["service"],
                "entity_id": exec_res["entity_id"],
                "service_data": exec_res.get("service_data") or {},
            }
            thinking = exec_res.get("thinking", "")
            if thinking:
                trace("DecideAction", f"💭 {thinking}")
            trace("DecideAction",
                   f"decided: {exec_res['domain']}.{exec_res['service']} "
                   f"on {exec_res['entity_id']} → routing to [ExecuteAction]")
            return "action"

        # decision == "done"
        shared["final_summary"] = exec_res.get("summary", "Request handled.")
        trace("DecideAction", "nothing more to do → routing to [Respond]")
        return "respond"


# ---------------------------------------------------------------------------
# 3. Execute a single service call
# ---------------------------------------------------------------------------

class ExecuteAction(Node):
    """
    Perform the service call decided by DecideAction.

    Error handling:
      - Retries 2× with backoff for transient failures.
      - On final failure, records the error in history so the next
        DecideAction iteration sees it and can adapt (e.g. pick a
        different entity or give up gracefully).
      - Always routes back to DecideAction so the loop can continue
        or terminate cleanly — never crashes the flow.
    """

    def __init__(self):
        super().__init__(max_retries=2, wait=1)

    def prep(self, shared):
        action = shared["pending_action"]
        trace("ExecuteAction",
               f"calling {action['domain']}.{action['service']} "
               f"on {action['entity_id']} …")
        return action

    def exec(self, action):
        if self.cur_retry > 0:
            trace("ExecuteAction",
                   f"retry {self.cur_retry + 1}/{self.max_retries}")
        call_service(
            domain=action["domain"],
            service=action["service"],
            entity_id=action["entity_id"],
            service_data=action["service_data"],
        )
        return {"ok": True, "action": action}

    def exec_fallback(self, prep_res, exc):
        trace("ExecuteAction",
               f"⚠ giving up after {self.max_retries} attempts — "
               f"{type(exc).__name__}: {exc}")
        return {
            "ok": False,
            "action": prep_res,
            "error": f"{type(exc).__name__}: {exc}",
        }

    def post(self, shared, prep_res, exec_res):
        action = exec_res["action"]
        label = (f"{action['domain']}.{action['service']} "
                 f"→ {action['entity_id']}")

        if exec_res["ok"]:
            shared.setdefault("history", []).append(f"SUCCESS: {label}")
            trace("ExecuteAction", f"✅ {label}")
        else:
            # Record the failure so the LLM can see it on the next loop
            # and decide whether to retry differently or give up.
            shared.setdefault("history", []).append(
                f"FAILED: {label} ({exec_res['error']})"
            )
            trace("ExecuteAction", f"❌ {label} — {exec_res['error']}")

        # Clear the pending action before the next decision.
        shared.pop("pending_action", None)

        # Try to refresh the state snapshot so the next decision sees
        # the result of our action. If HA is momentarily unreachable,
        # keep the stale snapshot — the history entry still informs the LLM.
        try:
            entities = get_states()
            shared["entities"] = entities
            shared["state_snapshot"] = format_states_for_llm(entities)
            trace("ExecuteAction",
                   f"refreshed state ({len(entities)} entities) "
                   f"→ routing back to [DecideAction]")
        except HomeAssistantError as e:
            trace("ExecuteAction",
                   f"⚠ could not refresh state ({type(e).__name__}) — "
                   f"continuing with stale snapshot "
                   f"→ routing back to [DecideAction]")

        return "decide"


# ---------------------------------------------------------------------------
# 4. Produce the final natural-language response
# ---------------------------------------------------------------------------

class Respond(Node):
    """
    Terminal node. Assembles a final human-readable reply from the
    summary produced by DecideAction plus any error context.

    This node has no external calls → no retries needed.
    """

    def prep(self, shared):
        trace("Respond", "building final response …")
        return {
            "summary": shared.get("final_summary"),
            "history": shared.get("history", []),
            "error": shared.get("error"),
        }

    def exec(self, ctx):
        # If the very first GetHomeState call failed, we never got a
        # summary from the LLM. Craft a clear error message instead.
        if ctx["error"] and not ctx["summary"]:
            return (
                "I couldn't connect to Home Assistant to handle that "
                f"request.\n  Reason: {ctx['error']}\n"
                f"  Check: HA_URL, HA_TOKEN, and that Home Assistant is "
                f"running."
            )

        lines = [ctx["summary"]]
        if ctx["history"]:
            lines.append("")
            lines.append("Actions taken:")
            for h in ctx["history"]:
                lines.append(f"  • {h}")
        return "\n".join(lines)

    def post(self, shared, prep_res, exec_res):
        shared["response"] = exec_res
        trace("Respond", "done — flow complete")
        # Returning None ends the flow.
