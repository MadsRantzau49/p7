"""WSL controller: 1/2/4 cores, fixed four workers and 3 GiB; Chromium stays on UCloud."""

import argparse
import asyncio
import json

from _scaling import browser_worker, plan, run

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", action="store_true", help="Print trial design without running load")
    parser.add_argument("--browser", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.plan:
        print(json.dumps(plan(), indent=2))
    elif args.browser:
        asyncio.run(browser_worker())
    else:
        run()
