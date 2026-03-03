from pocketflow import Flow
from nodes import (
    CrawlPage,
    AnalyseHeaders,
    AnalyseContent,
    DecideNextCheck,
    ProbeErrorPage,
    ProbeRedirect,
    GenerateReport,
    ACTION_OK,
    ACTION_ERROR,
    ACTION_DONE,
    ACTION_DECIDE,
    ACTION_PROBE_ERROR_PAGE,
    ACTION_PROBE_REDIRECT,
)


def create_tester_flow() -> Flow:
    """
    Build and return the web-app security tester flow.

    Phase 1 – Collection (always runs)
        CrawlPage ─ok─▶ AnalyseHeaders ─ok─▶ AnalyseContent

    Phase 2 – Agentic probe loop
        DecideNextCheck ◀──decide── ProbeErrorPage
             │          ◀──decide── ProbeRedirect
             └──done──▶ GenerateReport

    Error path
        CrawlPage ─error─▶ GenerateReport
    """

    crawl = CrawlPage()
    headers = AnalyseHeaders()
    content = AnalyseContent()
    decide = DecideNextCheck()
    probe_error = ProbeErrorPage()
    probe_redirect = ProbeRedirect()
    report = GenerateReport()

    # ── Phase 1: linear collection ───────────────────────────────────────────
    crawl - ACTION_OK >> headers
    headers - ACTION_OK >> content
    content - ACTION_OK >> decide

    # ── Phase 2: agentic probe loop ──────────────────────────────────────────
    decide - ACTION_PROBE_ERROR_PAGE >> probe_error
    decide - ACTION_PROBE_REDIRECT >> probe_redirect
    decide - ACTION_DONE >> report

    probe_error - ACTION_DECIDE >> decide
    probe_redirect - ACTION_DECIDE >> decide

    # ── Error path: crawl failure goes straight to report ────────────────────
    crawl - ACTION_ERROR >> report

    return Flow(start=crawl)
