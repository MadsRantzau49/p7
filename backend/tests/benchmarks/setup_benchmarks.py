"""One-time dependency installation and production frontend build."""

import argparse
import os
import subprocess
import sys
from pathlib import Path


def main():
    """Install into the active Python environment, not a hidden benchmark environment."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true", help="WSL CPU controller needs no browser")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[3]
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "-r",
            str(root / "backend/requirements.txt"),
            "playwright",
            "pytest",
        ],
        check=True,
    )
    if not args.no_browser:
        subprocess.run([sys.executable, "-m", "playwright", "install", "--with-deps", "chromium"], check=True)
    env = {**os.environ, "VITE_BACKEND_API_PATH": "/api/"}
    subprocess.run(["npm", "ci"], cwd=root / "frontend", check=True)
    subprocess.run(["npm", "run", "build"], cwd=root / "frontend", env=env, check=True)
    print("Ready. Use this same Python environment for all runners.")


if __name__ == "__main__":
    main()
