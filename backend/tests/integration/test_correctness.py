"""Integration tests for trajectory retrieval and extraction (IT-1 to IT-7).

The reference dataset contains trajectories with predefined expected results
to verify NF3. Test data is rolled back after execution.
"""

import csv
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from database.connection import create_db_connection
from database.repositories.dataset_repository import DatasetRepository
from database.repositories.trajectory_repository import TrajectoryRepository
from models.bounding_box import BoundingBox
from models.date_range import DateRange
from models.uniformed_trajectories import UniformedTrajectories, UniformedTrajectoryPoint, VehicleType
from psycopg import Connection
from services.subtrajectory_service import build_subtrajectory

DATA = Path(__file__).parent.parent / "data" / "correctness"
BOX_A = BoundingBox(-9.596, 41.14, -9.592, 41.16)
BOX_B = BoundingBox(-9.578, 41.14, -9.574, 41.16)
# UTC+8, so a trip leaving A just after local midnight is still the previous day in UTC (IT-7)
TIME_ZONE = "Asia/Shanghai"
TOLERANCE = timedelta(milliseconds=1)


@dataclass
class ExpectedSubtrajectory:
    exit_a_time: datetime
    entry_b_time: datetime
    exit_a_longitude: float
    entry_b_longitude: float
    inner_point_times: list[datetime]


def read_reference() -> dict[str, list[UniformedTrajectoryPoint]]:
    """Read the reference trajectories as ordered points, keyed by trajectory label."""
    trajectories: dict[str, list[UniformedTrajectoryPoint]] = {}
    with open(DATA / "reference_trajectories.csv", newline="") as file:
        for row in csv.DictReader(file):
            trajectories.setdefault(row["trajectory"], []).append(
                UniformedTrajectoryPoint(
                    float(row["longitude"]),
                    datetime.fromisoformat(row["timestamp"]),
                    float(row["latitude"]),
                )
            )
    return trajectories


def read_expected() -> dict[str, list[ExpectedSubtrajectory]]:
    """Read the expected subtrajectories in exit order, keyed by trajectory label."""
    expected: dict[str, list[ExpectedSubtrajectory]] = {}
    with open(DATA / "expected_subtrajectories.csv", newline="") as file:
        for row in csv.DictReader(file):
            expected.setdefault(row["trajectory"], []).append(
                ExpectedSubtrajectory(
                    datetime.fromisoformat(row["exit_a_time"]),
                    datetime.fromisoformat(row["entry_b_time"]),
                    float(row["exit_a_longitude"]),
                    float(row["entry_b_longitude"]),
                    [datetime.fromisoformat(time) for time in row["inner_point_times"].split(";") if time],
                )
            )
    return expected


REFERENCE = read_reference()
EXPECTED = read_expected()


@pytest.fixture(scope="module")
def seeded() -> Iterator[tuple[Connection, dict[str, int]]]:
    """Insert every reference trajectory under a new city, yield their ids by label, then roll back."""
    name = f"pytest-{uuid.uuid4()}"
    with create_db_connection() as connection:
        try:
            dataset_repository = DatasetRepository(connection)
            trajectory_repository = TrajectoryRepository(connection)
            city = dataset_repository.get_or_create_city(name, TIME_ZONE)
            dataset_id = dataset_repository.create_dataset(name, city.city_id)

            labels = list(REFERENCE)
            cleaned = [
                UniformedTrajectories(label, VehicleType.TAXI, REFERENCE[label], city=name)
                for label in labels
            ]
            trajectory_ids = trajectory_repository.insert_trajectories(dataset_id, cleaned)
            yield connection, dict(zip(labels, trajectory_ids, strict=True))
        finally:
            connection.rollback()


def returned_rows(
    connection: Connection, trajectory_ids: dict[str, int], start_date: date | None, end_date: date | None
) -> dict[str, list[dict[str, Any]]]:
    """Run the A-to-B query and group the rows of the reference trajectories by label."""
    labels = {trajectory_id: label for label, trajectory_id in trajectory_ids.items()}
    grouped: dict[str, list[dict[str, Any]]] = {label: [] for label in trajectory_ids}
    rows = TrajectoryRepository(connection).get_subtrajectories(BOX_A, BOX_B, start_date, end_date)
    for row in rows:
        if row["trajectory_id"] in labels:
            grouped[labels[row["trajectory_id"]]].append(row)
    return grouped


@pytest.fixture(scope="module")
def found(seeded: tuple[Connection, dict[str, int]]) -> dict[str, list[dict[str, Any]]]:
    """Run the query once without date bounds and group the rows by reference trajectory."""
    connection, trajectory_ids = seeded
    return returned_rows(connection, trajectory_ids, None, None)


@pytest.mark.parametrize("label", list(REFERENCE))
def test_reference_trajectory_gives_exactly_its_expected_subtrajectories(
    found: dict[str, list[dict[str, Any]]], label: str
):
    """Every expected subtrajectory is returned, and nothing else, with the right exit, entry and points."""
    rows = found[label]
    expected = EXPECTED.get(label, [])
    assert len(rows) == len(expected)

    points_by_time = {point.point_timestamp: point for point in REFERENCE[label]}
    for row, want in zip(rows, expected, strict=True):
        assert abs(row["exit_a_time"] - want.exit_a_time) < TOLERANCE
        assert abs(row["entry_b_time"] - want.entry_b_time) < TOLERANCE
        assert row["exit_a_longitude"] == pytest.approx(want.exit_a_longitude)
        assert row["entry_b_longitude"] == pytest.approx(want.entry_b_longitude)

        # Only the points recorded strictly between the exit and the entry, in order
        assert row["point_timestamps"] == want.inner_point_times
        inner_points = [points_by_time[time] for time in want.inner_point_times]
        assert row["longitudes"] == pytest.approx([point.longitude for point in inner_points])
        assert row["latitudes"] == pytest.approx([point.latitude for point in inner_points])


def test_it3_has_no_recorded_point_inside_a():
    """IT-3 only tests segment-based membership if none of its points lie inside A."""
    assert not any(
        BOX_A.min_longitude <= point.longitude <= BOX_A.max_longitude
        and BOX_A.min_latitude <= point.latitude <= BOX_A.max_latitude
        for point in REFERENCE["IT-3"]
    )


def test_it4_bounding_box_overlaps_b(seeded: tuple[Connection, dict[str, int]]):
    """IT-4 only tests the exact check if its trip passes the bounding box filter for B."""
    connection, trajectory_ids = seeded
    row = connection.execute(
        "SELECT trip && ST_MakeEnvelope(%s, %s, %s, %s, 4326)::stbox"
        " FROM trajectories WHERE trajectory_id = %s",
        (
            BOX_B.min_longitude,
            BOX_B.min_latitude,
            BOX_B.max_longitude,
            BOX_B.max_latitude,
            trajectory_ids["IT-4"],
        ),
    ).fetchone()
    assert row is not None
    assert row[0] is True


def test_it7_trip_after_local_midnight_reaches_the_local_date_filter(
    seeded: tuple[Connection, dict[str, int]],
):
    """IT-7: a trip leaving A at 00:00:48 local time on 2 July, still 1 July in UTC, is returned and kept."""
    connection, trajectory_ids = seeded
    local_day = date(2013, 7, 2)

    [row] = returned_rows(connection, trajectory_ids, local_day, local_day)["IT-7"]
    assert row["exit_a_time"].date() == date(2013, 7, 1)

    subtrajectory = build_subtrajectory(row, DateRange(local_day, local_day), 1)
    assert subtrajectory is not None
    assert subtrajectory.exit_a_time.date() == local_day


def test_restricting_to_trajectory_ids_returns_exactly_their_subtrajectories(
    seeded: tuple[Connection, dict[str, int]], found: dict[str, list[dict[str, Any]]]
):
    """Opening a cluster searches only its members' trajectories and gives the same rows for them."""
    connection, trajectory_ids = seeded
    wanted = [trajectory_ids["IT-1"], trajectory_ids["IT-6"]]

    rows = TrajectoryRepository(connection).get_subtrajectories(
        BOX_A, BOX_B, None, None, trajectory_ids=wanted
    )

    assert {row["trajectory_id"] for row in rows} == set(wanted)
    assert rows == found["IT-1"] + found["IT-6"]
    assert (
        TrajectoryRepository(connection).get_subtrajectories(BOX_A, BOX_B, None, None, trajectory_ids=[])
        == []
    )
