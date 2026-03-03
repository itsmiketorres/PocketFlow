# Web App Security Tester

An LLM-powered security testing agent that crawls a web application, passively analyses it for all ten OWASP Top 10 (2021) categories, runs targeted follow-up probes, and produces a developer-friendly Markdown report.

> **Important:** Only test web applications you own or have **explicit written permission** to test. Unauthorised security testing is illegal in most jurisdictions.

## What It Tests

| OWASP Category | What the agent checks |
|---|---|
| **A01** Broken Access Control | CSRF-less forms, direct object reference URLs, admin links in source, open redirect parameters |
| **A02** Cryptographic Failures | Forms posting over HTTP, mixed content links, hardcoded secrets/API keys/JWTs in source, permissive Cache-Control, missing HSTS, insecure cookie flags |
| **A03** Injection | Reflected input in HTML (XSS), `eval()`/`innerHTML`/`document.write()` patterns, template injection indicators, SQL error strings, missing CSP |
| **A04** Insecure Design | Flows skipping auth steps, predictable password-reset tokens in source |
| **A05** Security Misconfiguration | Missing/weak security headers (CSP, X-Frame-Options, Referrer-Policy, Permissions-Policy), version disclosure in `Server`/`X-Powered-By`, error pages leaking paths or stack traces, debug toolbars, directory listing |
| **A06** Vulnerable & Outdated Components | JS library version strings matching known vulnerable releases, deprecated CDN URLs; version disclosure on error pages cross-referenced against EOL status |
| **A07** Identification & Auth Failures | Login forms missing `autocomplete="off"`, session tokens in URLs, long-lived plaintext "remember me" cookies |
| **A08** Software & Data Integrity | `<script>` tags missing Subresource Integrity (`integrity` + `crossorigin`) |
| **A09** Security Logging & Monitoring | Unhandled exceptions or stack traces reaching the client |
| **A10** Server-Side Request Forgery | Form fields or URL params that accept a URL as input (`?url=`, `?fetch=`, `?proxy=`) |

## Getting Started

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. Export your OpenAI API key:
   ```bash
   export OPENAI_API_KEY="your-api-key-here"
   ```

3. Verify your setup:
   ```bash
   python utils.py
   ```

4. Run against the built-in demo target:
   ```bash
   python main.py
   ```

5. Test your own app:
   ```bash
   python main.py https://your-app.example.com
   ```

6. Test multiple URLs in one run:
   ```bash
   python main.py https://app.example.com https://api.example.com/docs
   ```

## Automation with `run_scan.sh`

A shell script is provided for CI pipelines, cron jobs, or one-command local runs. It handles virtualenv creation, dependency installation, and output capture.

```bash
# Make it executable (once)
chmod +x run_scan.sh

# Scan a single URL
./run_scan.sh https://my-app.example.com

# Scan multiple URLs
./run_scan.sh https://app.example.com https://api.example.com

# Read URLs from a file (one per line, comments with #)
./run_scan.sh -f urls.txt

# Write the report to a file (also prints to stdout)
./run_scan.sh -o report.md https://my-app.example.com
```

### GitHub Actions example

```yaml
- name: Security scan
  env:
    OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
  run: |
    cd cookbook/pocketflow-web-app-tester
    chmod +x run_scan.sh
    ./run_scan.sh -o "$GITHUB_STEP_SUMMARY" https://staging.example.com
```

## How It Works

The flow has two distinct phases: a **linear collection phase** that always runs, followed by an **agentic probe loop** where `DecideNextCheck` iterates until no further probes add value.

```mermaid
flowchart LR
    subgraph collection["Phase 1 &middot; Collection (always runs)"]
        direction TB
        CrawlPage --> AnalyseHeaders
        AnalyseHeaders --> AnalyseContent
    end

    subgraph loop["Phase 2 &middot; Agentic Probe Loop"]
        direction TB
        DecideNextCheck -->|error_page| ProbeErrorPage
        DecideNextCheck -->|redirect| ProbeRedirect
        ProbeErrorPage -->|decide| DecideNextCheck
        ProbeRedirect -->|decide| DecideNextCheck
    end

    AnalyseContent -->|ok| DecideNextCheck
    DecideNextCheck -->|done| GenerateReport
    CrawlPage -->|error| GenerateReport
```

Each probe feeds its findings back into `DecideNextCheck`, which re-evaluates what (if anything) remains to be tested before handing off to `GenerateReport`.

### Node responsibilities

| Node | Phase | What it does |
|---|---|---|
| **CrawlPage** | Collection | Fetches the target URL; extracts response headers, forms, and links |
| **AnalyseHeaders** | Collection | LLM audits all HTTP security headers across the OWASP Top 10 |
| **AnalyseContent** | Collection | LLM reviews page body, forms, and links for all OWASP A01–A10 concerns |
| **DecideNextCheck** | Loop | Agentic decision node: reviews findings, picks the next probe, or exits |
| **ProbeErrorPage** | Loop | Requests a non-existent path; checks error page for version/path disclosure (A05, A06, A09) |
| **ProbeRedirect** | Loop | Injects a canary URL into redirect params to confirm open-redirect exploitability (A01) |
| **GenerateReport** | Exit | Collates all findings into a prioritised Markdown report with OWASP mappings |

### Error handling

- `fetch_page` never raises — network failures are captured in an `error` field, and `CrawlPage` routes directly to `GenerateReport` with a partial result.
- Every LLM call is wrapped via `_safe_llm_findings` / `_safe_llm_decision`; YAML parse failures or API errors produce an empty findings list rather than aborting the scan.
- `DecideNextCheck` guards against unexpected LLM action values using `VALID_PROBE_ACTIONS` and defaults to `done` rather than looping indefinitely.
- `GenerateReport` has a plain-text fallback if the final LLM call fails.

## Example Output

```
PocketFlow Web App Security Tester
===================================
Testing 1 target(s)...

============================================================
  Target: https://httpbin.org
============================================================
  Fetching https://httpbin.org ...
  status=200  forms=0  links=12
  Analysing security headers ...
  Header findings: 4
  Analysing page content ...
  Content findings: 1
  Deciding next probe ...
  Next action: error_page
  Probing error page: https://httpbin.org/this-path-should-not-exist-pf-tester ...
  Error-page findings: 0
  Deciding next probe ...
  Next action: done
  Generating security report ...

────────────────────────────────────────────────────────────
## Security Test Report

### Executive Summary
The application is missing several important security headers ...

#### [MEDIUM] Missing Content-Security-Policy
| Field | Value |
|---|---|
| **OWASP Category** | A05:2021 – Security Misconfiguration |
| **Severity** | medium |

**What was found**  No `Content-Security-Policy` header is present.
**Why it matters**  Without a CSP, browsers will execute any inline script...
**How to fix it**   Add: `Content-Security-Policy: default-src 'self'`

### Remediation Priority
1. [HIGH] Missing HSTS — browsers may fall back to HTTP...
...
────────────────────────────────────────────────────────────
```

## Project Structure

```
pocketflow-web-app-tester/
├── main.py            # Entry point — accepts URLs as CLI arguments
├── flow.py            # Wires nodes using shared action constants
├── nodes.py           # Seven node classes, helper functions, action constants
├── prompts.py         # All LLM prompt templates (one builder per node)
├── utils.py           # LLM wrapper, HTTP fetch, HTML extraction, YAML parsing
├── run_scan.sh        # Shell script for automated / CI scans
└── requirements.txt   # Python dependencies
```

## Files

| File | Description |
|---|---|
| `main.py` | Entry point — accepts URLs as CLI arguments |
| `flow.py` | Wires all nodes using action constants from `nodes.py` |
| `nodes.py` | Seven node classes, shared helpers (`_safe_llm_findings`, `_append_findings`, formatters), and all action/config constants |
| `prompts.py` | Every LLM prompt template extracted into named builder functions with shared YAML footer fragments |
| `utils.py` | `call_llm`, `fetch_page`, `extract_forms_and_links`, YAML parsing utilities |
| `run_scan.sh` | Shell wrapper: creates venv, installs deps, accepts `-f` URL-file and `-o` output-file flags |
| `requirements.txt` | Python dependencies |

## Extending the Tester

- **Add a `ProbeFormInjection` node** that submits a `'` payload to each form and checks the response for SQL error patterns (A03 – Injection).
- **Add an `AnalyseAPI` node** that fetches a JSON endpoint and asks the LLM to check for sensitive field exposure and missing auth (A01, A02).
- **Add a `ProbeAuthBypass` node** that requests authenticated-looking URLs without a session cookie and checks if content is still served (A01).
- **Batch mode** — use `BatchFlow` to scan a list of URLs concurrently.
- **CI integration** — use `run_scan.sh -o` to pipe the report into a GitHub Actions step summary or Slack webhook.
