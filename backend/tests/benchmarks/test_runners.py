"""Fast checks of standalone entry points and experiment designs; no database/load."""

import asyncio
import importlib
import itertools
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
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


@pytest.mark.parametrize(
    ("counts", "total", "valid"),
    [
        ({"Porto": 2012328, "Beijing": 349252}, 2361580, True),
        ({"Porto": 2012328}, 2012328, False),
        ({"Porto": 2012328, "Beijing": 349252}, 2361581, False),
    ],
)
def test_dataset_guard_uses_current_schema(monkeypatch, counts, total, valid):
    """Validate joined city counts and total trajectories without using legacy tables."""
    monkeypatch.syspath_prepend(str(HERE))
    common = importlib.import_module("_common")
    connection_module = importlib.import_module("database.connection")
    conn = MagicMock()
    conn.execute.return_value.fetchall.return_value = list(counts.items())
    conn.execute.return_value.fetchone.return_value = (total,)
    context = MagicMock()
    context.__enter__.return_value = conn
    monkeypatch.setattr(connection_module, "create_db_connection", lambda: context)
    if valid:
        assert common.check_dataset() == counts
    else:
        with pytest.raises(ValueError, match="Expected full report datasets"):
            common.check_dataset()
    statements = "\n".join(call.args[0] for call in conn.execute.call_args_list)
    assert "JOIN datasets USING (dataset_id)" in statements
    assert "JOIN cities USING (city_id)" in statements
    assert "SELECT count(*) FROM trajectories" in statements
    assert "uniformed_trajectories" not in statements and "FROM trips" not in statements


def test_legacy_database_fails_with_actionable_message(monkeypatch):
    """A pre-migration schema must not silently produce a misleading benchmark."""
    from psycopg.errors import UndefinedTable

    monkeypatch.syspath_prepend(str(HERE))
    common = importlib.import_module("_common")
    connection_module = importlib.import_module("database.connection")
    context = MagicMock()
    context.__enter__.return_value.execute.side_effect = UndefinedTable("trajectories missing")
    monkeypatch.setattr(connection_module, "create_db_connection", lambda: context)
    with pytest.raises(RuntimeError, match="Use the migrated p7 database"):
        common.check_dataset()


def test_visible_route_count_matches_distinct_trajectory_filter(monkeypatch):
    """Many traversals of one trajectory must not bypass main's minimum-count filter."""
    monkeypatch.syspath_prepend(str(HERE))
    performance = importlib.import_module("performance")
    routes = [
        {"count": 1, "members": [None] * 8, "points": [0, 1]},
        {"count": 6, "members": [None] * 6, "points": [0, 1]},
        {"count": 7, "members": [None] * 7, "points": [0]},
    ]
    assert performance.visible_route_count(routes) == 1
    assert performance.visible_route_count(routes[:1]) == 1  # Slider clamps to the largest count.
    assert performance.visible_route_count([]) == 0
