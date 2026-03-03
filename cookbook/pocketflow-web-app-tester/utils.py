import os
import re
from urllib.parse import urlparse
import requests
import yaml
from openai import OpenAI


# ── LLM ──────────────────────────────────────────────────────────────────────

def call_llm(prompt: str) -> str:
    """Call the OpenAI chat API and return the response text.

    Raises RuntimeError on API-level failures so callers can handle them
    without catching broad Exception types.
    """
    api_key = os.environ.get("OPENAI_API_KEY", "")
    if not api_key:
        raise RuntimeError(
            "OPENAI_API_KEY is not set. Export it before running: "
            "export OPENAI_API_KEY='your-key'"
        )
    try:
        client = OpenAI(api_key=api_key)
        r = client.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "user", "content": prompt}],
        )
        return r.choices[0].message.content
    except Exception as exc:
        raise RuntimeError(f"LLM call failed: {exc}") from exc


# ── HTTP helpers ──────────────────────────────────────────────────────────────

# Headers that mimic a real browser so servers respond normally.
_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

_MAX_BODY_CHARS = 8_000  # keep context window reasonable


def fetch_page(url: str, timeout: int = 10) -> dict:
    """Fetch *url* with a GET request.

    Always returns a dict with keys:
        url (str), status_code (int|None), headers (dict), body (str), error (str|None)

    Never raises — network errors are captured in the ``error`` field so the
    flow can decide how to handle them gracefully.
    """
    try:
        resp = requests.get(
            url,
            headers=_BROWSER_HEADERS,
            timeout=timeout,
            allow_redirects=True,
        )
        return {
            "url": str(resp.url),   # may differ from input after redirects
            "status_code": resp.status_code,
            "headers": dict(resp.headers),
            "body": resp.text[:_MAX_BODY_CHARS],
            "error": None,
        }
    except requests.Timeout:
        return {"url": url, "status_code": None, "headers": {}, "body": "",
                "error": f"Request timed out after {timeout}s"}
    except requests.ConnectionError as exc:
        return {"url": url, "status_code": None, "headers": {}, "body": "",
                "error": f"Connection error: {exc}"}
    except requests.RequestException as exc:
        return {"url": url, "status_code": None, "headers": {}, "body": "",
                "error": f"Request failed: {exc}"}


def _normalise_href(href: str, base_url: str) -> str:
    """Resolve *href* to an absolute HTTPS/HTTP URL, or return '' if unusable."""
    if href.startswith("http://") or href.startswith("https://"):
        return href
    if href.startswith("/"):
        parsed = urlparse(base_url)
        return f"{parsed.scheme}://{parsed.netloc}{href}"
    return ""


def extract_forms_and_links(html: str, base_url: str) -> dict:
    """Lightweight HTML scrape: extract <form> actions and <a href> links.

    Returns ``{"forms": [...], "links": [...]}``
    """
    forms = re.findall(r'<form[^>]*action=["\']?([^"\'> ]+)', html, re.IGNORECASE)
    raw_links = re.findall(r'href=["\']([^"\'> ]+)', html, re.IGNORECASE)

    seen: dict[str, None] = {}
    for href in raw_links:
        resolved = _normalise_href(href, base_url)
        if resolved:
            seen[resolved] = None  # use dict to preserve insertion order

    return {"forms": forms, "links": list(seen)[:20]}  # cap at 20


# ── YAML helpers ─────────────────────────────────────────────────────────────

def extract_yaml_block(text: str) -> str:
    """Return the content inside the first ```yaml … ``` fence, or the raw text."""
    match = re.search(r"```yaml(.*?)```", text, re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else text.strip()


def parse_yaml_safely(block: str) -> dict:
    """Parse *block* as YAML.

    On the first failure, applies a heuristic fix that wraps bare scalar
    values in YAML block-scalar style (handles LLM output that contains
    colons in string values).

    Raises ValueError with the original block if the text cannot be parsed
    after both attempts.
    """
    try:
        result = yaml.safe_load(block)
        return result if isinstance(result, dict) else {}
    except yaml.YAMLError:
        pass

    fixed_lines = []
    for line in block.splitlines():
        if re.match(r"^[a-z_]+:", line) and "|" not in line:
            key, _, val = line.partition(":")
            fixed_lines.append(f"{key}: |")
            val = val.strip()
            if val:
                fixed_lines.append(f"  {val}")
        else:
            fixed_lines.append(line)

    try:
        result = yaml.safe_load("\n".join(fixed_lines))
        return result if isinstance(result, dict) else {}
    except yaml.YAMLError as exc:
        raise ValueError(f"Could not parse LLM YAML:\n{block}") from exc


if __name__ == "__main__":
    # Quick smoke test — run with: python utils.py
    print("=== LLM test ===")
    print(call_llm("Reply with exactly the word: OK"))

    print("\n=== fetch_page test ===")
    result = fetch_page("https://httpbin.org/get")
    print(f"status={result['status_code']}  error={result['error']}")
    print("Content-Type:", result["headers"].get("Content-Type"))
