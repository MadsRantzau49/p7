"""Run directly with `python test_scale.py`; optionally pass `-m extra_test` for large inputs."""

import json
import os
import shutil
import sys
from pathlib import Path
from statistics import median
from time import perf_counter

import pytest

if __name__ == "__main__":
    # Let pytest set up the project's paths before importing the application below.
    command = [__file__, "-s", "-m", "slow", *sys.argv[1:]]
    if "--help" in sys.argv or "-h" in sys.argv:
        raise SystemExit(pytest.main(command))
    from _common import new_run, summary

    out = new_run("fixtures")
    os.environ["P7_BENCHMARK_RESULT"] = str(out / "measurements.jsonl")
    code = pytest.main(command)
    summary(out, [f"CSV fixture benchmark pytest exit code: {code}"])
    raise SystemExit(code)

from helpers.similarity_steps.route_clustering.clustering import cluster_routes

from benchmarks.datasets import (
    DATA,
    EXPECTED_CLUSTERS,
    LARGE_DATA,
    builder_fixtures,
    find_fixture,
    fixture_counts,
    in_ci,
    load_prefix,
    validate_members,
)
from benchmarks.prepare import generate_csv

DEFAULT_EPSILON = 100
GIB = 1024**3


def _available_ram() -> int | None:
    """Read available Linux memory, including tighter limits imposed by a container."""
    info = Path("/proc/meminfo")
    if not info.is_file():
        return None
    available = next(
        (
            int(line.split()[1]) * 1024
            for line in info.read_text().splitlines()
            if line.startswith("MemAvailable:")
        ),
        None,
    )
    # A container may expose host-wide MemAvailable but have a much smaller cgroup allocation.
    root = Path("/sys/fs/cgroup")
    for line in Path("/proc/self/cgroup").read_text().splitlines():
        hierarchy, controllers, group = line.split(":", 2)
        if hierarchy == "0" and not controllers:
            mount, maximum, current = root, "memory.max", "memory.current"
        elif "memory" in controllers.split(","):
            mount, maximum, current = root / "memory", "memory.limit_in_bytes", "memory.usage_in_bytes"
        else:
            continue
        directory = mount / group.lstrip("/")
        for parent in (directory, *directory.parents):
            if parent != mount and mount not in parent.parents:
                break
            limit, used = parent / maximum, parent / current
            if limit.is_file() and used.is_file():
                value = limit.read_text().strip()
                if value.isdigit():
                    remaining = max(0, int(value) - int(used.read_text()))
                    available = remaining if available is None else min(available, remaining)
    return available


def _input(workload: str, size: int) -> Path:
    if workload == "porto":
        return DATA / ("porto_sample.csv" if size <= 1000 else "bench_porto.csv")

    if size >= 1_000_000:
        # Porto-jitter averages 22 points/path; spread has exactly three.
        needed = size * (12 if workload == "porto-jitter" else 4) * 1024
        _require_ram(f"{size:,} {workload} paths", needed)
    name = f"bench_{workload}-{size}.csv"
    if (existing := find_fixture(name)) is not None:
        return existing
    if in_ci():
        pytest.skip(f"{name} is not in the checkout; CI uses committed CSVs only")
    disk_bytes = size * (3072 if workload == "porto-jitter" else 384)
    if size >= 1_000_000 and shutil.disk_usage(DATA).free < disk_bytes:
        pytest.skip(f"Preparing {size:,} {workload} paths needs about {disk_bytes / GIB:.1f} GiB free disk")
    print(f"Preparing {name} (outside the timer)…", flush=True)
    _, path = generate_csv(DATA / name, workload, size, 42, DATA / "porto_sample.csv")
    return path


def _require_ram(label: str, needed: int) -> None:
    available = _available_ram()
    if available is None or available < needed:
        free = "unknown" if available is None else f"{available / GIB:.1f} GiB"
        pytest.skip(f"{label}: estimated {needed / GIB:.1f} GiB RAM; available: {free}")


def _benchmark(
    path: Path,
    size: int | None,
    *,
    repeats: int = 3,
    workload: str = "",
    epsilon: float = DEFAULT_EPSILON,
) -> None:
    max_points = max(3_000_000, (size or 0) * 30)
    if path.parent == LARGE_DATA and size is None:
        # An arbitrary builder file need not average <=30 points/path like the generated inputs.
        size, max_points = fixture_counts(path)
        _require_ram(path.name, 2048 * size + 512 * max_points)
    paths = load_prefix(path, size, max_points)
    band = EXPECTED_CLUSTERS.get((path.name, len(paths), epsilon))
    if epsilon == DEFAULT_EPSILON and workload in ("dense", "spread"):
        expected = len(paths) if workload == "dense" else (len(paths) + 1) // 2
        band = expected, expected
    elif epsilon == DEFAULT_EPSILON and workload == "porto-jitter" and band is None:
        band = 2, 1000

    times = []
    counts = []
    for _ in range(repeats):
        start = perf_counter()
        routes = cluster_routes(paths, epsilon)
        times.append(perf_counter() - start)
        validate_members(paths, routes)
        counts.append(len(routes))
        del routes

    clusters = counts[0]
    assert all(count == clusters for count in counts)
    if band is not None:
        assert band[0] <= clusters <= band[1]
    print(
        f"{path.name}: {len(paths):,} paths, ε={epsilon:g} m, "
        f"{clusters:,} clusters, median {median(times):.6f} s"
    )
    if output := os.getenv("P7_BENCHMARK_RESULT"):
        with Path(output).open("a") as stream:
            print(
                json.dumps(
                    {
                        "fixture": path.name,
                        "paths": len(paths),
                        "epsilon": epsilon,
                        "clusters": clusters,
                        "times": times,
                    }
                ),
                file=stream,
            )


@pytest.mark.slow
@pytest.mark.parametrize("epsilon", [0, 1, 5.5, 100, 10_000], ids=lambda value: f"{value:g}m")
@pytest.mark.parametrize(
    ("filename", "size"),
    [pytest.param("tiny.csv", 5, id="tiny-5"), pytest.param("porto_sample.csv", 250, id="porto-250")],
)
def test_epsilon_sweep(filename, size, epsilon):
    """Measure the same paths at different tolerances."""
    _benchmark(DATA / filename, size, epsilon=epsilon)


@pytest.mark.slow
@pytest.mark.parametrize(
    ("workload", "size"),
    [
        ("porto", 1000),
        ("porto", 10_000),
        ("porto", 36_466),
        ("porto-jitter", 1000),
        ("porto-jitter", 10_000),
        ("porto-jitter", 100_000),
        ("spread", 250),
        ("spread", 500),
        ("spread", 1000),
        ("spread", 100_000),
        ("dense", 250),
        ("dense", 500),
        ("dense", 1000),
    ],
)
def test_clustering_scale(workload, size):
    """Measure clustering as the number of paths increases."""
    _benchmark(_input(workload, size), size, workload=workload)


@pytest.mark.extra_test
@pytest.mark.parametrize(
    ("workload", "size"),
    [
        pytest.param("spread", 1_000_000, id="spread-1M"),
        pytest.param("porto-jitter", 1_000_000, id="porto-1M"),
        pytest.param("porto-jitter", 10_000_000, id="porto-10M"),
        pytest.param("porto-jitter", 100_000_000, id="porto-100M"),
    ],
)
def test_large_clustering(workload, size):
    """One full, uninstrumented clustering pass on the selected number of subpaths."""
    _benchmark(_input(workload, size), size, repeats=1, workload=workload)


@pytest.mark.parametrize(
    "fixture",
    [
        pytest.param(
            p, id=p.stem, marks=pytest.mark.extra_test if p.parent == LARGE_DATA else pytest.mark.slow
        )
        for p in builder_fixtures()
    ],
)
def test_builder_fixture(fixture):
    """Exercise builder fixtures; local-only files require the extra_test marker."""
    _benchmark(fixture, None, repeats=1)
