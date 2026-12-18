"""Aggregate-only readiness check using the same role and run as the application."""
import argparse
import json
import os
import sys


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--scope", required=True, choices=["taiko-full"])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    from .access import BUDGET
    from .production import acceptance
    service = os.environ.get("TAIKO_DA2_SERVICE")
    if service not in BUDGET or service == "viewer":
        raise ValueError("select a Python service")
    domains = BUDGET[service][1]
    for domain in domains:
        if args.apply:
            with acceptance(domain) as cur:
                cur.execute("SELECT current_setting('transaction_read_only')")
                if cur.fetchone() != ("on",):
                    raise ValueError("read-only mode required")
    print(json.dumps(dict(service=service, domains=domains, dry_run=not args.apply)))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("HOLD", type(exc).__name__, file=sys.stderr)
        sys.exit(2)
