"""NF6 (UT-16): identical ordered input and parameters give identical clustering results.

The input is porto_sample.csv: 1,000 real Porto subtrajectories exported from the database.
The whole grouping run (ClusteringService.find_routes) is repeated in the same process, and in
new processes with different hash seeds, so the iteration order of sets and dictionaries cannot
change the result between runs of the system.
"""

import csv
import hashlib
import os
import subprocess
import sys
from datetime import UTC, datetime
from itertools import groupby
from pathlib import Path

import pytest
from models.similarity import Route
from models.subtrajectory import Subtrajectory
from models.uniformed_trajectories import UniformedTrajectoryPoint
from services.clustering_service import ClusteringService

BACKEND = Path(__file__).resolve().parents[2]
REFERENCE = BACKEND / "tests" / "data" / "trajectories" / "porto_sample.csv"
EPSILON = 100  # metres, the default of the search endpoint


def read_subtrajectories() -> list[Subtrajectory]:
    """Read the reference subtrajectories in file order, keeping their database trajectory ids."""
    subtrajectories = []
    with open(REFERENCE, newline="", encoding="utf-8-sig") as file:
        for _, group in groupby(csv.DictReader(file), key=lambda row: row["trajectory_id"]):
            rows = list(group)
            points = [
                UniformedTrajectoryPoint(
                    float(row["longitude"]),
                    datetime.fromisoformat(row["timestamp"]).replace(tzinfo=UTC),
                    float(row["latitude"]),
                )
                for row in rows
            ]
            subtrajectories.append(
                Subtrajectory(
                    len(subtrajectories) + 1,
                    int(rows[0]["database_trajectory_id"]),
                    points[0].point_timestamp,
                    points[-1].point_timestamp,
                    points,
                )
            )
    return subtrajectories


def cluster_reference() -> list[Route]:
    """Run the whole grouping on the reference subtrajectories."""
    routes = ClusteringService().find_routes(read_subtrajectories(), EPSILON)
    assert routes is not None
    return routes


def digest(routes: list[Route]) -> str:
    """Fingerprint every route: its representative points, count and members, in order."""
    return hashlib.sha256(repr(routes).encode()).hexdigest()


@pytest.fixture(scope="module")
def first_run() -> list[Route]:
    """Cluster the reference subtrajectories once for the comparisons below."""
    return cluster_reference()


def test_reference_input_forms_several_routes(first_run: list[Route]):
    """The comparison is only meaningful if the input is split into several routes of different sizes."""
    assert len(first_run) > 1
    assert len({route.count for route in first_run}) > 1


def test_repeated_run_gives_identical_routes(first_run: list[Route]):
    """A second run in the same process gives the same routes, counts, members and order."""
    assert cluster_reference() == first_run


@pytest.mark.parametrize("hash_seed", ["1", "2"])
def test_new_process_gives_identical_routes(first_run: list[Route], hash_seed: str):
    """A new process with a different hash seed gives the same routes, as a restarted server would."""
    environment = {
        **os.environ,
        "PYTHONHASHSEED": hash_seed,
        "PYTHONPATH": os.pathsep.join([str(BACKEND / "src"), str(BACKEND / "tests")]),
    }
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            "from unit.test_determinism import cluster_reference, digest; print(digest(cluster_reference()))",
        ],
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )
    assert child.stdout.split()[-1] == digest(first_run)
