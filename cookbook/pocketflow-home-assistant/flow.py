"""
Flow wiring for the Home Assistant automation agent.

Happy-path graph:

    ┌───────────────┐  decide   ┌───────────────┐  action   ┌───────────────┐
    │ GetHomeState  │ ────────► │ DecideAction  │ ────────► │ ExecuteAction │
    └───────────────┘           └───────────────┘           └───────────────┘
                                        ▲     │                    │
                                        │     │ respond            │ decide
                                        └─────┼────────────────────┘
                                              ▼
                                      ┌───────────────┐
                                      │   Respond     │
                                      └───────────────┘

Failure paths:

    GetHomeState ──respond──► Respond          (HA completely unreachable)
    DecideAction ──respond──► Respond          (LLM retries exhausted)
    ExecuteAction ──decide──► DecideAction     (service call failed; logged
                                                in history for the LLM)

The flow itself is wrapped in HomeAutomationFlow — a thin Flow subclass
whose prep() validates the environment *before* any node runs (fast-fail)
and whose post() records timing & final status (diagnostics).  An outer
try/except around the orchestration catches any truly unexpected exception
that escapes all node-level handling.
"""

import os
import time

from pocketflow import Flow

from nodes import DecideAction, ExecuteAction, GetHomeState, Respond
from utils.log import trace, debug


class HomeAutomationFlow(Flow):
    """
    A Flow subclass that adds pre-flight validation and post-run
    diagnostics around the standard PocketFlow orchestration.

    PocketFlow lifecycle:
        _run(shared)  →  prep(shared)  →  _orch(shared)  →  post(shared, …)

    prep()  – validates env vars, records start time, logs the flow map.
    _orch() – overridden to wrap the inner loop in a safety-net catch-all
              so a truly unexpected error still produces a usable response.
    post()  – logs elapsed time and outcome status.
    """

    # ------------------------------------------------------------------
    # prep: pre-flight checks BEFORE any node runs
    # ------------------------------------------------------------------
    def prep(self, shared):
        trace("Flow", "starting home automation flow")
        start = time.monotonic()

        # --- Pre-flight: environment sanity ---
        errors = []

        ha_token = os.environ.get("HA_TOKEN", "").strip()
        if not ha_token:
            errors.append(
                "HA_TOKEN is not set. "
                "Create one at: Profile → Security → Long-Lived Access Tokens"
            )

        ha_url = os.environ.get("HA_URL", "http://homeassistant.local:8123")
        if not ha_url.startswith(("http://", "https://")):
            errors.append(
                f"HA_URL ('{ha_url}') does not start with http:// or https://"
            )

        # Warn (not fail) if the chosen LLM provider looks misconfigured.
        # The Node retry/fallback will handle the actual failure; this
        # just gives a head start on diagnosis.
        from utils.call_llm import _resolve_provider, _get_model, _validate_env
        try:
            name, entry = _resolve_provider()
            _validate_env(name, entry)
            debug("flow",
                  f"pre-flight: LLM provider '{name}' validated "
                  f"(model={_get_model(entry)})")
        except ValueError as e:
            errors.append(str(e))

        if errors:
            # Store errors but don't abort — let the nodes handle
            # the actual failures with their retry/fallback logic.
            # This just gives the user an early heads-up.
            for err in errors:
                trace("Flow", f"⚠ pre-flight warning: {err}")
            shared["_preflight_warnings"] = errors

        if not shared.get("user_request"):
            shared["error"] = "No user_request provided in shared state."
            shared["response"] = (
                "No request was provided. "
                "Pass a request string: python main.py \"turn off the lights\""
            )
            trace("Flow", "⚠ aborting: empty user_request")
            return {"start": start, "aborted": True}

        # --- Log the wiring for debugging ---
        debug("flow", "node wiring:")
        debug("flow", "  GetHomeState -decide-> DecideAction")
        debug("flow", "  GetHomeState -respond-> Respond  (HA unreachable)")
        debug("flow", "  DecideAction -action-> ExecuteAction")
        debug("flow", "  DecideAction -respond-> Respond  (done / fallback)")
        debug("flow", "  ExecuteAction -decide-> DecideAction  (re-evaluate)")

        return {"start": start, "aborted": False}

    # ------------------------------------------------------------------
    # _orch: wrap orchestration in a safety-net catch-all
    # ------------------------------------------------------------------
    def _orch(self, shared, params=None):
        """
        Run the standard PocketFlow orchestration loop but catch any
        truly unexpected exception that escapes all node-level handling.

        This is a last-resort net: if everything is wired correctly,
        node exec_fallback + post routing handles all errors before
        they reach here.  But if a bug in wiring or an unforeseeable
        failure slips through, the user still gets a readable response
        instead of a raw traceback.
        """
        prep_res = (params or {**self.params})
        if prep_res.get("aborted"):
            trace("Flow", "orchestration skipped (pre-flight abort)")
            return None

        try:
            return super()._orch(shared, params)
        except Exception as exc:
            trace("Flow",
                  f"⚠ unexpected error escaped node handling — "
                  f"{type(exc).__name__}: {exc}")
            debug("flow", f"exception details: {exc!r}")

            shared.setdefault("history", []).append(
                f"UNEXPECTED: {type(exc).__name__}: {exc}"
            )
            shared["error"] = f"Unexpected: {type(exc).__name__}: {exc}"
            shared["response"] = (
                f"An unexpected error occurred: {type(exc).__name__}: {exc}\n\n"
                f"Actions completed before the error:\n"
                + "\n".join(
                    f"  • {h}" for h in shared.get("history", [])
                )
            )
            return None

    # ------------------------------------------------------------------
    # post: log timing and outcome
    # ------------------------------------------------------------------
    def post(self, shared, prep_res, exec_res):
        if prep_res and not prep_res.get("aborted"):
            elapsed = time.monotonic() - prep_res["start"]
            iterations = shared.get("iteration", 0)
            actions = len(shared.get("history", []))
            has_error = bool(shared.get("error"))
            status = "ERROR" if has_error else "OK"

            trace("Flow",
                  f"completed in {elapsed:.2f}s — status={status}, "
                  f"iterations={iterations}, actions={actions}")

            if shared.get("_preflight_warnings") and has_error:
                trace("Flow",
                      "tip: pre-flight warnings were raised — check "
                      "them above for likely root cause")

        return exec_res


def create_home_automation_flow() -> HomeAutomationFlow:
    """Build and return the home automation agent flow."""
    get_state = GetHomeState()
    decide = DecideAction()
    execute = ExecuteAction()
    respond = Respond()

    # Happy path: fetch state → decide → (maybe act → decide again) → respond
    get_state - "decide" >> decide
    decide - "action" >> execute
    execute - "decide" >> decide  # loop: re-evaluate after each action
    decide - "respond" >> respond

    # Failure path: if GetHomeState exhausts retries, skip to respond
    get_state - "respond" >> respond

    return HomeAutomationFlow(start=get_state)
