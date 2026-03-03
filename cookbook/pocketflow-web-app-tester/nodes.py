"""
Security testing nodes for the PocketFlow Web App Tester.

Each node handles one focused concern.  All LLM calls return structured YAML;
parse errors are caught and result in an empty findings list so the flow always
continues rather than crashing mid-run.
"""

from urllib.parse import urlparse
import re

from pocketflow import Node
from utils import (
    call_llm,
    fetch_page,
    extract_forms_and_links,
    extract_yaml_block,
    parse_yaml_safely,
)
from prompts import (
    analyse_headers_prompt,
    analyse_content_prompt,
    decide_next_check_prompt,
    probe_error_page_prompt,
    generate_report_prompt,
)


# ── Flow action constants ────────────────────────────────────────────────────
# Used by nodes *and* flow.py to wire transitions; a single source of truth.

ACTION_OK = "ok"
ACTION_ERROR = "error"
ACTION_DONE = "done"
ACTION_DECIDE = "decide"
ACTION_PROBE_ERROR_PAGE = "error_page"
ACTION_PROBE_REDIRECT = "redirect"

VALID_PROBE_ACTIONS = frozenset({ACTION_PROBE_ERROR_PAGE, ACTION_PROBE_REDIRECT, ACTION_DONE})

# Error-page probe path
_ERROR_PROBE_PATH = "/this-path-should-not-exist-pf-tester"

# Open-redirect detection
_REDIRECT_PARAM_PATTERN = re.compile(
    r"\b(next|url|redirect|return|goto|dest|target|continue|forward)\b",
    re.IGNORECASE,
)
_REDIRECT_REPLACE_PATTERN = re.compile(
    r"(next|url|redirect|return|goto|dest|target|continue|forward)=[^&]*",
    re.IGNORECASE,
)
_CANARY_URL = "https://example.com"

# Truncation limits
_FINDING_DESC_MAX = 400
_FINDING_REC_MAX = 300
_FINDING_SUMMARY_MAX = 120

# ── Shared helpers ───────────────────────────────────────────────────────────

def _safe_llm_findings(prompt: str, category: str) -> list[dict]:
    """Call the LLM, parse YAML, and return a findings list.

    Returns an empty list (rather than raising) if the LLM call or YAML parse
    fails, so a single flaky response never aborts the whole scan.
    """
    try:
        raw = call_llm(prompt)
        result = parse_yaml_safely(extract_yaml_block(raw))
        findings = result.get("findings") or []
        for f in findings:
            f.setdefault("category", category)
        return findings
    except (RuntimeError, ValueError) as exc:
        print(f"  [!] LLM/parse error in {category}: {exc}")
        return []


def _safe_llm_decision(prompt: str, node_name: str) -> dict:
    """Call the LLM and return a parsed decision dict.

    Falls back to ``{"action": ACTION_DONE}`` on any failure.
    """
    try:
        raw = call_llm(prompt)
        return parse_yaml_safely(extract_yaml_block(raw))
    except (RuntimeError, ValueError) as exc:
        print(f"  [!] {node_name} LLM error: {exc} — defaulting to done")
        return {"action": ACTION_DONE}


def _append_findings(shared: dict, findings: list[dict]) -> None:
    """Safely extend the shared findings list."""
    shared.setdefault("findings", []).extend(findings)


def _format_findings_summary(findings: list[dict]) -> str:
    """One-line-per-finding summary for the decision prompt."""
    if not findings:
        return "None yet."
    return "\n".join(
        f"- [{f.get('severity', '?').upper()}] "
        f"{f.get('title') or f.get('header', '?')}: "
        f"{str(f.get('issue') or f.get('description', ''))[:_FINDING_SUMMARY_MAX]}"
        for f in findings
    )


def _format_findings_detail(findings: list[dict]) -> str:
    """Detailed per-finding text used inside the report prompt."""
    return "\n\n".join(
        f"### Finding {i + 1}\n"
        f"- **Category:** {f.get('category', '?')}\n"
        f"- **Title:** {f.get('title') or f.get('header', '?')}\n"
        f"- **Severity:** {f.get('severity', '?')}\n"
        f"- **OWASP:** {f.get('owasp', 'N/A')}\n"
        f"- **Description:** {str(f.get('description') or f.get('issue', ''))[:_FINDING_DESC_MAX]}\n"
        f"- **Recommendation:** {str(f.get('recommendation', ''))[:_FINDING_REC_MAX]}"
        for i, f in enumerate(findings)
    )


def _format_finding_line(f: dict) -> str:
    """One-line fallback summary for a single finding."""
    return (
        f"- **[{f.get('severity', '?').upper()}]** "
        f"{f.get('title') or f.get('header', '?')} "
        f"({f.get('owasp', '')}) — "
        f"{str(f.get('description') or f.get('issue', ''))[:200]}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# 1. CrawlPage
# ─────────────────────────────────────────────────────────────────────────────

class CrawlPage(Node):
    def prep(self, shared):
        return shared["target_url"]

    def exec(self, url):
        print(f"  Fetching {url} ...")
        page = fetch_page(url)
        if not page["error"]:
            page.update(extract_forms_and_links(page["body"], page["url"]))
        else:
            page["forms"] = []
            page["links"] = []
        return page

    def post(self, shared, prep_res, exec_res):
        if exec_res["error"]:
            print(f"  [!] Could not reach {exec_res['url']}: {exec_res['error']}")
            shared["crawl_error"] = exec_res["error"]
            shared["page"] = exec_res
            shared.setdefault("findings", [])
            return ACTION_ERROR

        shared["page"] = exec_res
        print(
            f"  status={exec_res['status_code']}  "
            f"forms={len(exec_res['forms'])}  "
            f"links={len(exec_res['links'])}"
        )
        return ACTION_OK


# ─────────────────────────────────────────────────────────────────────────────
# 2. AnalyseHeaders
# ─────────────────────────────────────────────────────────────────────────────

class AnalyseHeaders(Node):
    def prep(self, shared):
        page = shared["page"]
        return page["url"], page["headers"]

    def exec(self, inputs):
        url, headers = inputs
        print("  Analysing security headers ...")
        header_text = "\n".join(f"{k}: {v}" for k, v in headers.items()) or "(none)"
        prompt = analyse_headers_prompt(url, header_text)
        return _safe_llm_findings(prompt, "Security Headers")

    def post(self, shared, prep_res, exec_res):
        _append_findings(shared, exec_res)
        print(f"  Header findings: {len(exec_res)}")
        return ACTION_OK


# ─────────────────────────────────────────────────────────────────────────────
# 3. AnalyseContent
# ─────────────────────────────────────────────────────────────────────────────

class AnalyseContent(Node):
    def prep(self, shared):
        page = shared["page"]
        return page["url"], page["body"], page["forms"], page["links"]

    def exec(self, inputs):
        url, body, forms, links = inputs
        print("  Analysing page content ...")
        prompt = analyse_content_prompt(url, body, forms, links)
        return _safe_llm_findings(prompt, "Content / Client-Side")

    def post(self, shared, prep_res, exec_res):
        _append_findings(shared, exec_res)
        print(f"  Content findings: {len(exec_res)}")
        return ACTION_OK


# ─────────────────────────────────────────────────────────────────────────────
# 4. DecideNextCheck
# ─────────────────────────────────────────────────────────────────────────────

class DecideNextCheck(Node):
    def prep(self, shared):
        return shared["page"], shared.get("findings", []), shared.get("checks_done", [])

    def exec(self, inputs):
        page, findings, checks_done = inputs
        url = page["url"]
        findings_text = _format_findings_summary(findings)
        checks_text = ", ".join(checks_done) if checks_done else "none"

        print("  Deciding next probe ...")
        prompt = decide_next_check_prompt(url, checks_text, findings_text)
        return _safe_llm_decision(prompt, "DecideNextCheck")

    def post(self, shared, prep_res, exec_res):
        action = exec_res.get("action", ACTION_DONE)

        if action not in VALID_PROBE_ACTIONS:
            print(f"  [!] Unknown action '{action}' from LLM; treating as done")
            action = ACTION_DONE

        print(f"  Next action: {action}")
        shared.setdefault("checks_done", [])
        if action != ACTION_DONE:
            shared["checks_done"].append(action)
        return action


# ─────────────────────────────────────────────────────────────────────────────
# 5. ProbeErrorPage
# ─────────────────────────────────────────────────────────────────────────────

class ProbeErrorPage(Node):
    def prep(self, shared):
        parsed = urlparse(shared["page"]["url"])
        return f"{parsed.scheme}://{parsed.netloc}{_ERROR_PROBE_PATH}"

    def exec(self, probe_url):
        print(f"  Probing error page: {probe_url} ...")
        return fetch_page(probe_url)

    def post(self, shared, prep_res, exec_res):
        if exec_res["error"]:
            print(f"  [!] Error page probe failed: {exec_res['error']}")
            return ACTION_DECIDE

        prompt = probe_error_page_prompt(exec_res["status_code"], exec_res["body"])
        findings = _safe_llm_findings(prompt, "Error Page Disclosure")
        _append_findings(shared, findings)
        print(f"  Error-page findings: {len(findings)}")
        return ACTION_DECIDE


# ─────────────────────────────────────────────────────────────────────────────
# 6. ProbeRedirect
# ─────────────────────────────────────────────────────────────────────────────

class ProbeRedirect(Node):
    def prep(self, shared):
        links = shared["page"].get("links", [])
        return next(
            (link for link in links if _REDIRECT_PARAM_PATTERN.search(link)),
            None,
        )

    def exec(self, candidate):
        if not candidate:
            print("  No redirect candidate found; skipping probe.")
            return None

        probed = _REDIRECT_REPLACE_PATTERN.sub(
            lambda m: f"{m.group(1)}={_CANARY_URL}",
            candidate,
        )
        print(f"  Probing redirect: {probed} ...")
        result = fetch_page(probed)
        result["probed_url"] = probed
        return result

    def post(self, shared, prep_res, exec_res):
        if exec_res is None:
            return ACTION_DECIDE

        if exec_res.get("error"):
            print(f"  [!] Redirect probe failed: {exec_res['error']}")
            return ACTION_DECIDE

        final_url = exec_res.get("url", "")
        probed_url = exec_res.get("probed_url", "")

        if "example.com" in final_url:
            finding = {
                "category": "Open Redirect",
                "title": "Confirmed Open Redirect",
                "severity": "high",
                "owasp": "A01:2021 – Broken Access Control",
                "description": (
                    f"The server followed a redirect to an attacker-supplied external domain.\n"
                    f"Probe URL : {probed_url}\n"
                    f"Final URL : {final_url}\n\n"
                    "An attacker can craft a link using the trusted domain that silently "
                    "forwards victims to a phishing or malware site."
                ),
                "recommendation": (
                    "Validate redirect targets server-side against an explicit allowlist "
                    "of trusted paths or domains. Never redirect to a value taken directly "
                    "from a query parameter without validation. "
                    "For internal-only redirects, accept only relative paths and prepend "
                    "your own origin."
                ),
            }
            shared.setdefault("findings", []).append(finding)
            print("  Open redirect CONFIRMED.")
        else:
            print(f"  Redirect probe inconclusive (final URL: {final_url}).")

        return ACTION_DECIDE


# ─────────────────────────────────────────────────────────────────────────────
# 7. GenerateReport
# ─────────────────────────────────────────────────────────────────────────────

class GenerateReport(Node):
    def prep(self, shared):
        url = shared.get("page", {}).get("url") or shared.get("target_url", "unknown")
        return url, shared.get("findings", [])

    def exec(self, inputs):
        url, findings = inputs
        print("  Generating security report ...")

        if not findings:
            return (
                f"## Security Test Report\n\n"
                f"**Target:** {url}\n\n"
                "No issues were identified during the automated scan.\n\n"
                "> Note: A clean automated scan does not guarantee the absence of "
                "vulnerabilities. Manual review and authenticated testing are recommended."
            )

        findings_text = _format_findings_detail(findings)
        prompt = generate_report_prompt(url, findings_text, len(findings))

        try:
            return call_llm(prompt)
        except RuntimeError as exc:
            lines = [
                f"## Security Test Report\n",
                f"**Target:** {url}  |  **Findings:** {len(findings)}\n",
                f"*(LLM report generation failed: {exc})*\n\n",
                "### Raw Findings\n",
            ]
            for f in findings:
                lines.append(_format_finding_line(f) + "\n")
            return "".join(lines)

    def post(self, shared, prep_res, exec_res):
        shared["report"] = exec_res
        return ACTION_DONE
