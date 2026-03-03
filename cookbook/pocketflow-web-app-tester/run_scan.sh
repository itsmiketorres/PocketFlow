#!/usr/bin/env bash
#
# run_scan.sh – Automate PocketFlow Web App Security Tester scans
#
# Usage
# -----
#   ./run_scan.sh                           # scan DEFAULT_URLS from main.py
#   ./run_scan.sh https://my-app.test       # scan one URL
#   ./run_scan.sh url1 url2 url3            # scan multiple URLs
#   ./run_scan.sh -f urls.txt               # scan every URL in a file (one per line)
#   ./run_scan.sh -o report.md https://app  # write the report to a file
#
# Environment
# -----------
#   OPENAI_API_KEY   (required)  Your OpenAI API key
#   VENV_DIR         (optional)  Path to a virtualenv; default: ./venv
#
# CI example (GitHub Actions)
# ---------------------------
#   - name: Security scan
#     env:
#       OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
#     run: |
#       cd cookbook/pocketflow-web-app-tester
#       ./run_scan.sh -o "$GITHUB_STEP_SUMMARY" https://staging.example.com

set -euo pipefail

# ── Defaults ─────────────────────────────────────────────────────────────────

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${VENV_DIR:-"${SCRIPT_DIR}/venv"}"
OUTPUT_FILE=""
URL_FILE=""
URLS=()

# ── Parse arguments ──────────────────────────────────────────────────────────

usage() {
    cat <<EOF
Usage: $(basename "$0") [OPTIONS] [URL ...]

Options:
  -f FILE   Read target URLs from FILE (one per line)
  -o FILE   Write console output to FILE (in addition to stdout)
  -h        Show this help message

If no URLs or -f are given, the default targets in main.py are used.
EOF
    exit 0
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -f)
            URL_FILE="$2"
            shift 2
            ;;
        -o)
            OUTPUT_FILE="$2"
            shift 2
            ;;
        -h|--help)
            usage
            ;;
        -*)
            echo "Unknown option: $1" >&2
            usage
            ;;
        *)
            URLS+=("$1")
            shift
            ;;
    esac
done

# ── Read URLs from file if provided ─────────────────────────────────────────

if [[ -n "$URL_FILE" ]]; then
    if [[ ! -f "$URL_FILE" ]]; then
        echo "Error: URL file not found: $URL_FILE" >&2
        exit 1
    fi
    while IFS= read -r line || [[ -n "$line" ]]; do
        # Skip blank lines and comments
        line="${line%%#*}"
        line="${line// /}"
        [[ -z "$line" ]] && continue
        URLS+=("$line")
    done < "$URL_FILE"
fi

# ── Pre-flight checks ───────────────────────────────────────────────────────

if [[ -z "${OPENAI_API_KEY:-}" ]]; then
    echo "Error: OPENAI_API_KEY is not set." >&2
    echo "  export OPENAI_API_KEY='sk-...'" >&2
    exit 1
fi

# ── Set up virtualenv if needed ──────────────────────────────────────────────

if [[ ! -d "$VENV_DIR" ]]; then
    echo "Creating virtualenv at ${VENV_DIR} ..."
    python3 -m venv "$VENV_DIR"
fi

# shellcheck disable=SC1091
source "${VENV_DIR}/bin/activate"

echo "Installing / updating dependencies ..."
pip install -q -r "${SCRIPT_DIR}/requirements.txt"

# ── Run the scan ─────────────────────────────────────────────────────────────

run_scan() {
    if [[ ${#URLS[@]} -gt 0 ]]; then
        python "${SCRIPT_DIR}/main.py" "${URLS[@]}"
    else
        python "${SCRIPT_DIR}/main.py"
    fi
}

if [[ -n "$OUTPUT_FILE" ]]; then
    echo "Output will also be written to: ${OUTPUT_FILE}"
    run_scan | tee "$OUTPUT_FILE"
else
    run_scan
fi
