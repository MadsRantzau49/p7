"""WSL controller: 1/4 WSL cores crossed with WSL-only versus WSL + UCloud."""

import argparse
import asyncio
import json

from _scaling import browser_worker, plan, run

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", action="store_true", help="Print trial design without running load")
    parser.add_argument("--browser", choices=("Porto", "Beijing"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.plan:
        print(json.dumps(plan(combined=True), indent=2))
    elif args.browser:
        asyncio.run(browser_worker(combined=True, city=args.browser))
    else:
        run(combined=True)
