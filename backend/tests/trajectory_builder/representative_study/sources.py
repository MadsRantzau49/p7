"""Where a study search gets its A-to-B subtrajectories: the real database or a builder fixture."""

from __future__ import annotations

import csv
from datetime import date, datetime, time
from itertools import groupby

from models.bounding_box import BoundingBox
from models.date_range import DateRange
from models.subtrajectory import Subtrajectory
from models.uniformed_trajectories import UniformedTrajectoryPoint

from trajectory_builder.schema import DATA_DIRECTORY, HEADER


def from_database(
    area_a: BoundingBox,
    area_b: BoundingBox,
    dates: DateRange,
    start_time: time | None,
    end_time: time | None,
) -> list[Subtrajectory]:
    """Run the same query the app's search uses."""
    # Imported here so the study server starts, and fixtures work, without a database.
    from database.connection import create_db_connection
    from database.repositories.trajectory_repository import TrajectoryRepository
    from services.subtrajectory_service import SubtrajectoryService

    with create_db_connection() as connection:
        service = SubtrajectoryService(TrajectoryRepository(connection))
        return service.find_subtrajectories(area_a, area_b, dates, start_time, end_time)


def fixture_names() -> list[str]:
    """CSV fixtures from the trajectory builder that a search can use instead of the database."""
    return sorted(path.name for path in DATA_DIRECTORY.glob("*.csv"))


def from_fixture(name: str, area_a: BoundingBox, area_b: BoundingBox) -> list[Subtrajectory]:
    """Cut each fixture trajectory from its last point in A to the next point in B.

    This approximates the database query (which cuts at the area borders) closely enough to try
    the study without a database. Each further A-then-B pass gives another subtrajectory.
    """
    if name not in fixture_names():
        raise ValueError(f"Unknown fixture {name!r}")
    with (DATA_DIRECTORY / name).open(encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream)
        if next(reader, None) != list(HEADER):
            raise ValueError("Expected a trajectory builder CSV")
        rows = list(reader)

    subtrajectories: list[Subtrajectory] = []
    for number, (_, group) in enumerate(groupby(rows, key=lambda row: row[0]), start=1):
        points = [
            UniformedTrajectoryPoint(float(row[4]), datetime.fromisoformat(row[3]), float(row[5]))
            for row in group
        ]
        last_in_a = None
        for index, point in enumerate(points):
            if _inside(point, area_a):
                last_in_a = index
            elif last_in_a is not None and _inside(point, area_b):
                piece = points[last_in_a : index + 1]
                subtrajectories.append(
                    Subtrajectory(
                        len(subtrajectories) + 1,
                        number,
                        piece[0].point_timestamp,
                        piece[-1].point_timestamp,
                        piece,
                    )
                )
                last_in_a = None
    return subtrajectories


def _inside(point: UniformedTrajectoryPoint, area: BoundingBox) -> bool:
    return (
        area.min_longitude <= point.longitude <= area.max_longitude
        and area.min_latitude <= point.latitude <= area.max_latitude
    )


def parse_date(value: str | None) -> date | None:
    """Read an optional yyyy-mm-dd date from the coordinator form."""
    return date.fromisoformat(value) if value else None


def parse_time(value: str | None) -> time | None:
    """Read an optional hh:mm time from the coordinator form."""
    return time.fromisoformat(value) if value else None
