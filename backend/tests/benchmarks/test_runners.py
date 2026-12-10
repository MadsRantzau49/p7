"""Fast checks of standalone entry points and experiment designs; no database/load."""

import asyncio
import importlib
import itertools
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

HERE = Path(__file__).resolve().parent


@pytest.mark.parametrize(
    "name",
    [
        "setup_benchmarks",
        "serve",
        "performance",
        "scalability",
        "date_ranges",
        "database_performance",
        "concurrent_users",
        "cpu_scaling",
        "combined_scaling",
        "test_scale",
    ],
)
def test_standalone_help(name):
    """Every runner starts directly from its directory without PYTHONPATH."""
    result = subprocess.run(
        [sys.executable, f"{name}.py", "--help"], cwd=HERE, capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout.lower()


@pytest.mark.parametrize(("name", "expected"), [("cpu_scaling", 612), ("combined_scaling", 512)])
def test_report_design(name, expected):
    """Check trial counts, CPU permutations and balanced server/core ordering."""
    result = subprocess.run(
        [sys.executable, f"{name}.py", "--plan"],
        cwd=HERE,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    trials = json.loads(result.stdout)
    assert sum(t["n"] for t in trials) == expected
    if name == "cpu_scaling":
        orders = [tuple(dict.fromkeys(t["cores"] for t in trials if t["round"] == r)) for r in range(1, 7)]
        assert set(orders) == set(itertools.permutations((1, 2, 4)))
        for city, n, cores in itertools.product(("Porto", "Beijing"), (1, 16), (1, 2, 4)):
            assert sum((t["city"], t["n"], t["cores"]) == (city, n, cores) for t in trials) == 6
    else:
        for city in ("Porto", "Beijing"):
            orders = [
                [(t["cores"], t["servers"]) for t in trials if t["city"] == city and t["round"] == r]
                for r in range(1, 5)
            ]
            assert all(len(set(column)) == 4 for column in zip(*orders, strict=True))


def query_for(module, city):
    """Construct the known expected query for a fake browser response."""
    corners, start, end, _ = module.CASES[city]
    query = dict(start_date=start, end_date=end, epsilon="100")
    for prefix, (lat, lon) in zip(("a_", "a_max_", "b_", "b_max_"), corners, strict=True):
        query[prefix + "latitude"] = lat
        query[prefix + "longitude"] = lon
    return "http://127.0.0.1/api/subtrajectories/get?" + urlencode(query)


def test_burst_clock_and_verification(monkeypatch):
    """Use first-click/last-map timing, not median user latency."""
    monkeypatch.syspath_prepend(str(HERE))
    module = importlib.import_module("concurrent_users")
    url = query_for(module, "Porto")

    async def body():
        return [{"members": [None] * 1055}]

    response = SimpleNamespace(url=url, json=body)

    async def search(page):
        return [(1000, 1, response), (1100, 2, response)][page]

    monkeypatch.setattr(module, "_search", search)
    row = asyncio.run(module.measure_burst([0, 1], "Porto"))
    assert row == {"times": [1, 2], "burst_s": 2.1, "spread_ms": 100}

    async def wrong_body():
        return [{"members": []}]

    response.json = wrong_body
    with pytest.raises(ValueError, match="1055 traversals"):
        asyncio.run(module.measure_burst([0], "Porto"))


def test_duplicate_parameters_are_rejected(monkeypatch):
    """A request with two values for the same key is not the prescribed query."""
    monkeypatch.syspath_prepend(str(HERE))
    module = importlib.import_module("concurrent_users")
    with pytest.raises(ValueError):
        module._check_query("http://x/?epsilon=100&epsilon=1", {"epsilon": "100"})
