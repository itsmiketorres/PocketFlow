"""
Home Assistant REST API client.

Provides thin wrappers around the Home Assistant REST API for:
  - listing entity states
  - reading a single entity state
  - calling a service (turn_on, turn_off, set_temperature, ...)

All functions raise HomeAssistantError on failure so the PocketFlow
Node retry/fallback machinery can handle it cleanly.

Set HA_VERBOSITY=2 (or the legacy HA_DEBUG=1) to see every HTTP
request/response (method, path, status, body size, and timing) —
useful when a service call silently does nothing or returns an
unexpected shape.

Docs: https://developers.home-assistant.io/docs/api/rest/
"""

import os
import time

import requests

from utils.log import debug as _log_debug


class HomeAssistantError(RuntimeError):
    """Raised for any Home Assistant communication failure."""


def _dbg(msg: str) -> None:
    """Print an HA debug line (visible at HA_VERBOSITY>=2)."""
    _log_debug("ha", msg)


# ---------------------------------------------------------------------------
# Configuration helpers
# ---------------------------------------------------------------------------

def _base_url() -> str:
    url = os.environ.get("HA_URL", "http://homeassistant.local:8123").rstrip("/")
    return url


def _headers() -> dict:
    token = os.environ.get("HA_TOKEN")
    if not token:
        raise HomeAssistantError(
            "HA_TOKEN environment variable is not set.\n"
            "  Fix: In Home Assistant go to Profile → Security → "
            "Long-Lived Access Tokens → Create Token, then:\n"
            "    export HA_TOKEN='eyJ...'"
        )
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }


def _request(method: str, path: str, **kwargs):
    """
    Make an HTTP request to Home Assistant.

    Converts all network / HTTP / JSON errors into HomeAssistantError
    with an embedded diagnosis so callers (and users reading logs)
    immediately know which layer failed and how to fix it.
    """
    url = f"{_base_url()}{path}"
    body_preview = ""
    if "json" in kwargs:
        body_preview = f" body={kwargs['json']}"
    _dbg(f"→ {method} {path}{body_preview}")

    start = time.monotonic()
    try:
        response = requests.request(
            method,
            url,
            headers=_headers(),
            timeout=10,
            **kwargs,
        )
    except requests.exceptions.ConnectionError as e:
        elapsed = time.monotonic() - start
        _dbg(f"← connection error after {elapsed:.2f}s")
        raise HomeAssistantError(
            f"Could not connect to Home Assistant at {_base_url()} "
            f"after {elapsed:.2f}s.\n"
            f"  Check: HA_URL is correct, Home Assistant is running, "
            f"and the host is reachable from this machine.\n"
            f"  Underlying error: {type(e).__name__}: {e}"
        ) from e
    except requests.exceptions.Timeout as e:
        elapsed = time.monotonic() - start
        _dbg(f"← timeout after {elapsed:.2f}s")
        raise HomeAssistantError(
            f"Request to {path} timed out after {elapsed:.2f}s.\n"
            f"  Check: network latency, or Home Assistant may be "
            f"overloaded. Consider raising the timeout if this is "
            f"expected (large instance, slow network)."
        ) from e
    except requests.exceptions.RequestException as e:
        elapsed = time.monotonic() - start
        _dbg(f"← request error after {elapsed:.2f}s: {type(e).__name__}")
        raise HomeAssistantError(
            f"Request to {path} failed after {elapsed:.2f}s.\n"
            f"  {type(e).__name__}: {e}"
        ) from e

    elapsed = time.monotonic() - start
    _dbg(f"← {response.status_code} in {elapsed:.2f}s "
         f"({len(response.content)} bytes)")

    # Status-specific diagnoses — each tells the user exactly what to check.
    if response.status_code == 401:
        raise HomeAssistantError(
            f"Authentication failed (401) for {path}.\n"
            f"  Check: HA_TOKEN is valid and has not been revoked. "
            f"Regenerate it in Home Assistant if needed."
        )
    if response.status_code == 404:
        raise HomeAssistantError(
            f"Not found (404): {path}\n"
            f"  Check: entity_id / service name spelling, or the "
            f"integration that provides it may not be loaded."
        )
    if response.status_code == 400:
        raise HomeAssistantError(
            f"Bad request (400) for {path}.\n"
            f"  Response: {response.text[:300]}\n"
            f"  Check: service_data keys/types match what the "
            f"service expects."
        )
    if not response.ok:
        raise HomeAssistantError(
            f"Home Assistant returned {response.status_code} for {path}.\n"
            f"  Response: {response.text[:300]}"
        )

    try:
        return response.json()
    except ValueError as e:
        raise HomeAssistantError(
            f"Home Assistant returned invalid JSON for {path}.\n"
            f"  Content-Type: {response.headers.get('Content-Type')}\n"
            f"  First 200 chars: {response.text[:200]}\n"
            f"  Parse error: {e}"
        ) from e


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

# Domains the agent is allowed to see. Keeps the LLM context compact and
# prevents the agent from touching sensitive entities (locks, alarm panels).
_RELEVANT_DOMAINS = {
    "light",
    "switch",
    "climate",
    "cover",
    "fan",
    "media_player",
    "scene",
    "sensor",
    "binary_sensor",
}


def get_states() -> list[dict]:
    """
    Fetch all entity states from Home Assistant, filtered to relevant domains.

    Returns a list of simplified entity dicts:
        [{"entity_id": "light.kitchen", "state": "on",
          "friendly_name": "Kitchen Light", "attributes": {...}}, ...]
    """
    raw_states = _request("GET", "/api/states")

    entities = []
    for entity in raw_states:
        entity_id = entity.get("entity_id", "")
        domain = entity_id.split(".", 1)[0] if "." in entity_id else ""
        if domain not in _RELEVANT_DOMAINS:
            continue

        attrs = entity.get("attributes", {})
        entities.append({
            "entity_id": entity_id,
            "state": entity.get("state", "unknown"),
            "friendly_name": attrs.get("friendly_name", entity_id),
            # Keep a small subset of attributes that are useful for the LLM
            "attributes": {
                k: v for k, v in attrs.items()
                if k in ("brightness", "temperature", "current_temperature",
                         "hvac_mode", "unit_of_measurement", "device_class")
            },
        })

    _dbg(f"filtered {len(raw_states)} raw entities → "
         f"{len(entities)} in allowed domains")
    return entities


def get_entity_state(entity_id: str) -> dict:
    """Fetch the current state of a single entity."""
    data = _request("GET", f"/api/states/{entity_id}")
    attrs = data.get("attributes", {})
    return {
        "entity_id": data.get("entity_id", entity_id),
        "state": data.get("state", "unknown"),
        "friendly_name": attrs.get("friendly_name", entity_id),
        "attributes": attrs,
    }


def call_service(domain: str, service: str, entity_id: str,
                 service_data: dict | None = None) -> list:
    """
    Call a Home Assistant service.

    Examples:
        call_service("light", "turn_on", "light.kitchen", {"brightness": 200})
        call_service("climate", "set_temperature", "climate.living_room",
                     {"temperature": 21})

    Returns the list of changed states (may be empty).
    """
    payload = {"entity_id": entity_id}
    if service_data:
        payload.update(service_data)

    return _request("POST", f"/api/services/{domain}/{service}", json=payload)


def format_states_for_llm(entities: list[dict]) -> str:
    """
    Render a compact, LLM-friendly textual snapshot of entity states.

    Only includes enough detail for the model to make routing decisions
    without blowing up the context window.
    """
    if not entities:
        return "(no controllable entities found)"

    lines = []
    for e in entities:
        parts = [f"- {e['entity_id']}: {e['state']}"]
        name = e.get("friendly_name")
        if name and name != e["entity_id"]:
            parts.append(f"({name})")
        # Inline a couple of key attributes
        attrs = e.get("attributes", {})
        extras = []
        if "brightness" in attrs:
            extras.append(f"brightness={attrs['brightness']}")
        if "current_temperature" in attrs:
            extras.append(f"current_temp={attrs['current_temperature']}")
        if "temperature" in attrs:
            extras.append(f"set_temp={attrs['temperature']}")
        if extras:
            parts.append(f"[{', '.join(extras)}]")
        lines.append(" ".join(parts))

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Standalone test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    from utils.log import VERBOSITY, level_label
    print(f"Connecting to {_base_url()} …")
    print(f"Verbosity:  {VERBOSITY} ({level_label()})")
    print()
    states = get_states()
    print(f"Found {len(states)} relevant entities\n")
    print(format_states_for_llm(states[:10]))
