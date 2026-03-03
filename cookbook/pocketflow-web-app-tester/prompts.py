"""
LLM prompt templates for the Web App Security Tester.

Each function accepts the dynamic context for a single node and returns a
fully-formatted prompt string.  Keeping prompts here makes it easy to tune
the security-analysis instructions without touching node logic.
"""


# ── Shared YAML footer fragments ────────────────────────────────────────────

YAML_EMPTY_FINDINGS = """\
If no issues are found, return:
```yaml
findings: []
```"""

YAML_HEADER_FINDING = """\
Format your response as YAML inside a ```yaml block:

```yaml
findings:
  - header: <exact header name>
    severity: critical | high | medium | low | info
    owasp: <e.g. A05:2021 – Security Misconfiguration>
    present: true | false
    issue: |
      <one to two sentences describing the exact misconfiguration>
    recommendation: |
      <concrete fix, including an example value where applicable>
```"""

YAML_CONTENT_FINDING = """\
Format your response as YAML inside a ```yaml block:

```yaml
findings:
  - title: <short, specific title>
    severity: critical | high | medium | low | info
    owasp: <e.g. A03:2021 – Injection>
    description: |
      <what was found, where in the page, and why it is a risk>
    recommendation: |
      <concrete remediation step>
```"""

YAML_DECISION = """\
Return your decision as YAML inside a ```yaml block:

```yaml
thinking: |
  <step-by-step reasoning about what has been done and what is left>
action: error_page | redirect | done
reason: |
  <one to two sentences justifying the choice>
```"""


# ── Prompt builders ──────────────────────────────────────────────────────────

def analyse_headers_prompt(url: str, header_text: str) -> str:
    return f"""\
You are a senior application-security engineer auditing HTTP response headers for:
  {url}

### RESPONSE HEADERS RECEIVED
{header_text}

### YOUR TASK
Evaluate the headers against the OWASP Top 10 (2021).  For each issue found,
map it to the correct OWASP category.

Check every item in this list:

TRANSPORT & ENCRYPTION (A02:2021 – Cryptographic Failures)
- Strict-Transport-Security: must be present with max-age >= 31536000.
  Missing or short max-age means the browser may fall back to HTTP.
- Set-Cookie: every cookie must carry Secure, HttpOnly, and SameSite=Strict
  or SameSite=Lax.  Missing flags expose session tokens to theft/CSRF.

CLICKJACKING & FRAMING (A05:2021 – Security Misconfiguration)
- X-Frame-Options: should be DENY or SAMEORIGIN to prevent clickjacking.
- Content-Security-Policy frame-ancestors directive supersedes X-Frame-Options
  when both are present; confirm it is restrictive.

CONTENT SNIFFING & XSS (A03:2021 – Injection)
- X-Content-Type-Options: must be "nosniff" to block MIME-type confusion.
- Content-Security-Policy: must be present and restrict script-src, object-src,
  and base-uri.  Wildcard (*) or 'unsafe-inline'/'unsafe-eval' are findings.

INFORMATION LEAKAGE (A05:2021 – Security Misconfiguration)
- Server: revealing exact software name and version is a finding.
- X-Powered-By: any value is a finding (remove the header entirely).
- X-AspNet-Version / X-AspNetMvc-Version: remove these headers.

REFERRER & PERMISSIONS (A05:2021)
- Referrer-Policy: should be "no-referrer" or "strict-origin-when-cross-origin".
- Permissions-Policy: should restrict camera, microphone, geolocation, etc.

CACHING OF SENSITIVE DATA (A02:2021)
- Cache-Control: authenticated/sensitive responses must include
  "no-store, no-cache, must-revalidate".  Missing or permissive caching can
  expose session data via shared caches or browser history.

CROSS-ORIGIN POLICIES (A01:2021 – Broken Access Control)
- Access-Control-Allow-Origin: a wildcard (*) on non-public APIs is a finding.
- Cross-Origin-Opener-Policy and Cross-Origin-Resource-Policy should be set to
  "same-origin" on sensitive pages.

Return ONLY findings for headers that are missing or misconfigured.
{YAML_HEADER_FINDING}

{YAML_EMPTY_FINDINGS}"""


def analyse_content_prompt(url: str, body: str, forms: list, links: list) -> str:
    return f"""\
You are a senior application-security engineer doing a passive content review of:
  {url}

### PAGE BODY (first 8 000 chars)
{body}

### FORMS DETECTED
{forms}

### INTERNAL / EXTERNAL LINKS (sample, up to 20)
{links}

### YOUR TASK
Identify vulnerabilities or hardening gaps, mapping each to the OWASP Top 10 (2021).
Think carefully through every category below before responding.

A01:2021 – Broken Access Control
- Forms or links that perform sensitive actions (delete, admin, payment) without
  visible CSRF tokens or confirmation steps.
- Links exposing direct object references: e.g. /user/1234, /invoice/5678.
- Admin or management URLs visible in navigation or source comments.
- Open redirect parameters: ?next=, ?url=, ?redirect=, ?return=, ?goto=, ?dest=.

A02:2021 – Cryptographic Failures
- Forms whose action URL starts with http:// (password/card data sent over HTTP).
- Links to http:// resources (mixed content).
- Hardcoded secrets, API keys, tokens, passwords, or private keys in HTML/JS.
- JWT tokens embedded in page source.

A03:2021 – Injection
- Evidence of user-controlled input being reflected directly into HTML without
  encoding (potential reflected XSS).
- Dangerous JavaScript patterns: eval(), innerHTML = userInput, document.write().
- Template injection indicators: {{{{user_input}}}}, ${{{{expr}}}}.
- SQL-like error strings leaked into the page body.

A04:2021 – Insecure Design
- Functional flows that skip steps (e.g. checkout without authentication).
- "Remember me" or password-reset links with predictable tokens in source.

A05:2021 – Security Misconfiguration
- HTML comments containing TODO, FIXME, passwords, internal hostnames,
  internal IP addresses, file paths, or credentials.
- Debug mode indicators: stack traces, detailed error messages, debug toolbars.
- Default credentials or sample data still present.
- Directory listing indicators.

A06:2021 – Vulnerable and Outdated Components
- JavaScript library version strings (e.g. jquery-1.x, bootstrap 3.x) that
  correspond to known vulnerable releases.
- CDN script tags loading libraries from untrusted or deprecated URLs.

A07:2021 – Identification and Authentication Failures
- Login forms lacking autocomplete="off" on password fields.
- Session token values visible in URLs (?sessionid=, ?token=).
- "Remember me" implemented as a long-lived plaintext cookie value.

A08:2021 – Software and Data Integrity Failures
- <script src="..."> tags without integrity and crossorigin attributes
  (missing Subresource Integrity – SRI).
- Inline event handlers or script blocks that load external code dynamically.

A09:2021 – Security Logging and Monitoring Failures
- Verbose server error messages or stack traces surfaced in the page body
  (indicates errors are not being caught and sanitised server-side).

A10:2021 – Server-Side Request Forgery (SSRF)
- Form fields or URL parameters that accept a URL as input (e.g. ?url=,
  ?fetch=, ?endpoint=, ?proxy=), which could be abused to reach internal services.

Return ONLY genuine concerns – do not fabricate issues that are not evidenced
by the content above.

{YAML_CONTENT_FINDING}

{YAML_EMPTY_FINDINGS}"""


def decide_next_check_prompt(url: str, checks_text: str, findings_text: str) -> str:
    return f"""\
You are a web-security tester planning follow-up probes for: {url}

PROBES ALREADY COMPLETED: {checks_text}

FINDINGS SO FAR:
{findings_text}

AVAILABLE PROBES (pick at most one that has NOT been completed yet):

1. error_page
   Trigger: always useful; request a non-existent path and examine the error
   response for server/framework version disclosure, stack traces, or internal
   file paths (A05:2021 – Security Misconfiguration).

2. redirect
   Trigger: only if an open-redirect parameter was found in the content
   findings (e.g. ?next=, ?url=, ?redirect=). Confirms whether the server
   follows attacker-supplied redirect targets (A01:2021 – Broken Access Control).

3. done
   Select this when all relevant probes are complete and no further automated
   checks will add meaningful new findings.

DECISION RULES:
- Prefer "error_page" first if it has not been run yet.
- Select "redirect" only when an open-redirect indicator was found AND it has
  not been probed yet.
- Select "done" when all useful probes are exhausted.

{YAML_DECISION}"""


def probe_error_page_prompt(status: int, body: str) -> str:
    return f"""\
You are a web-security engineer analysing an error page response.

A request was made to a path that should not exist.
HTTP status returned: {status}

### RESPONSE BODY (truncated to 3 000 chars)
{body[:3000]}

### YOUR TASK
Determine whether this error page leaks sensitive information that helps an
attacker fingerprint or attack the system.  Check for:

A05:2021 – Security Misconfiguration
- Server software name and version (Apache 2.4.x, nginx/1.18, IIS 10.0, etc.)
- Framework or language version (PHP/7.4, ASP.NET MVC 5, Django 3.2, etc.)
- Absolute file-system paths (e.g. /var/www/html/app/controllers/…)
- Stack traces exposing internal class names, method signatures, or module paths
- Database driver or ORM error messages naming tables, columns, or connection strings
- Internal hostnames, IP addresses, or microservice URLs

A06:2021 – Vulnerable and Outdated Components
- If a version is disclosed, note whether it is a known EOL / vulnerable release

A09:2021 – Security Logging and Monitoring Failures
- Unhandled exceptions reaching the client indicate errors are not caught
  server-side, suggesting gaps in logging/alerting

Only report findings that are evidenced by the content above.

{YAML_CONTENT_FINDING}

{YAML_EMPTY_FINDINGS}"""


def generate_report_prompt(url: str, findings_text: str, total: int) -> str:
    return f"""\
You are a senior application-security engineer writing a findings report for a
development team. Your audience is developers, not executives — be precise,
practical, and evidence-based.

**Target scanned:** {url}
**Total findings:** {total}

### RAW FINDINGS
{findings_text}

### YOUR TASK
Write a well-structured Markdown security report with the following sections:

---

## Security Test Report

### Executive Summary
2–4 sentences covering: overall risk level, the most critical issues found,
and whether any OWASP Top 10 categories are entirely unrepresented (good news).

### Findings

For each finding write a subsection using this template:

#### [SEVERITY] Title
| Field | Value |
|---|---|
| **OWASP Category** | A0X:2021 – Name |
| **Severity** | critical / high / medium / low / info |

**What was found**
One to three sentences describing the exact evidence.

**Why it matters**
One to two sentences on the real-world exploit scenario.

**How to fix it**
Concrete, actionable remediation with an example where applicable.

---

### Remediation Priority

A numbered list ordering all fixes from highest to lowest impact. Format each
line as: `N. [SEVERITY] Title — one-sentence rationale`.

### Scope & Limitations
Briefly note that this was a passive/black-box scan and that authenticated
testing, DAST, and manual review are needed for full coverage.

---

Keep the tone direct and professional.  Do not add padding or filler sentences."""
