"""
PocketFlow – Web App Security Tester
=====================================
Usage
-----
# Test a single URL (default demo target)
python main.py

# Test one or more URLs of your choice
python main.py https://example.com
python main.py https://app.example.com https://api.example.com/docs

IMPORTANT
---------
Only test web applications you own or have explicit written permission to test.
Unauthorised security testing is illegal in most jurisdictions.
"""

import sys
from flow import create_tester_flow


# ── Safe-to-test public demo targets (change these to your own apps) ─────────
DEFAULT_URLS = [
    "https://httpbin.org",        # Public HTTP testing service
]


def run_test(url: str) -> None:
    banner = f"  Target: {url}  "
    print("\n" + "=" * (len(banner) + 4))
    print(f"  {banner}")
    print("=" * (len(banner) + 4))

    shared = {"target_url": url}
    flow = create_tester_flow()
    flow.run(shared)

    report = shared.get("report", "No report generated.")
    print("\n" + "─" * 60)
    print(report)
    print("─" * 60 + "\n")


def main() -> None:
    urls = sys.argv[1:] if len(sys.argv) > 1 else DEFAULT_URLS

    print("\nPocketFlow Web App Security Tester")
    print("===================================")
    print(f"Testing {len(urls)} target(s)...\n")

    for url in urls:
        run_test(url)

    print("All targets tested.")


if __name__ == "__main__":
    main()
