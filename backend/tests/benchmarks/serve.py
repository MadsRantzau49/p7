"""Serve the current API and built frontend together; Ctrl-C stops only this server."""

import argparse
import os
import subprocess
import sys
import time

from _common import ROOT


def make_app():
    """Mount the production frontend after the API routes."""
    from fastapi.staticfiles import StaticFiles
    from main import app

    dist = ROOT / "frontend/dist"
    if not (dist / "index.html").is_file():
        raise RuntimeError("Run python setup_benchmarks.py first (frontend/dist is missing).")
    app.mount("/", StaticFiles(directory=dist, html=True))
    return app


def main():
    """Run one server, or all three UCloud benchmark endpoints with --all."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18621)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--cpus", help="Linux CPU affinity, e.g. 0,1")
    parser.add_argument("--all", action="store_true", help="UCloud: ports 18621, 18622 and 18630")
    args = parser.parse_args()
    if args.all:
        children = []
        try:
            for port, workers, cpus in ((18621, 1, None), (18622, 1, None), (18630, 4, "0,1")):
                cmd = [sys.executable, __file__, "--port", str(port), "--workers", str(workers)]
                if cpus:
                    cmd += ["--cpus", cpus]
                children.append(subprocess.Popen(cmd))
            while True:
                if any(child.poll() is not None for child in children):
                    raise RuntimeError("A benchmark server exited; check for an occupied port above.")
                time.sleep(0.5)
        finally:
            for child in children:
                if child.poll() is None:
                    child.terminate()
                child.wait()
        return
    if args.cpus:
        os.sched_setaffinity(0, {int(cpu) for cpu in args.cpus.split(",")})
    import uvicorn

    uvicorn.run("serve:make_app", factory=True, host="127.0.0.1", port=args.port, workers=args.workers)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
