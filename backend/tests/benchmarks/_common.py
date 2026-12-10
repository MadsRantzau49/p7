"""Shared paths, result files and read-only database checks for standalone runners."""

import importlib.metadata
import json
import os
import platform
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from tempfile import mkdtemp

from benchmark_config import DATABASE_NAME

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SRC = ROOT / "backend/src"
for directory in (SRC, ROOT / "backend/tests"):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")
if DATABASE_NAME:
    os.environ["DATABASE_NAME"] = DATABASE_NAME


def runtime_info():
    """Return software versions without environment variables or credentials."""
    versions = {}
    for package in ("fastapi", "uvicorn", "psycopg", "psycopg-pool", "pyproj", "playwright"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            pass
    return {
        "host": platform.node(),
        "platform": platform.platform(),
        "python": sys.version,
        "packages": versions,
    }


def new_run(name):
    """Create a fresh result directory and record versions without credentials."""
    parent = HERE / "runs"
    parent.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = Path(mkdtemp(prefix=f"{stamp}-{name}-", dir=parent))
    revision = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=False
    )
    (out / "environment.json").write_text(
        json.dumps(
            {
                **runtime_info(),
                "revision": revision.stdout.strip(),
            },
            indent=2,
        )
        + "\n"
    )
    print(f"Results: {out}", flush=True)
    return out


def append_json(path, row):
    """Save each completed measurement so an interruption does not lose the run."""
    with path.open("a") as stream:
        print(json.dumps(row), file=stream)


def summary(out, lines):
    """Print and save the same summary."""
    text = "\n".join(lines) + "\n"
    (out / "summary.txt").write_text(text)
    print(text, end="", flush=True)


def check_dataset():
    """Refuse a partial database before collecting report measurements; never modify it."""
    from database.connection import create_db_connection
    from psycopg.errors import UndefinedTable

    try:
        with create_db_connection() as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            observed = dict(
                conn.execute("""
                    SELECT cities.name, count(*)
                    FROM trajectories
                    JOIN datasets USING (dataset_id)
                    JOIN cities USING (city_id)
                    GROUP BY cities.name
                """).fetchall()
            )
            result = conn.execute("SELECT count(*) FROM trajectories").fetchone()
            assert result is not None
            trajectories = result[0]
    except UndefinedTable as error:
        raise RuntimeError(
            "The selected database does not have this checkout's trajectories/datasets/cities schema. "
            "Use the migrated p7 database, not the legacy p7_old database. "
            "Check DATABASE_NAME in .env or benchmark_config.py. "
            "Do not recreate the shared database."
        ) from error
    expected = {"Porto": 2012328, "Beijing": 349252}
    if observed != expected or trajectories != sum(expected.values()):
        raise ValueError(
            f"Expected full report datasets {expected}; found {observed}, {trajectories} trajectories"
        )
    return observed
