"""Review the clustering's choice of representative, one cluster at a time.

`load_routes` finds the subtrajectories from area A to area B and clusters them exactly like the
backend does, marking which subtrajectory founded, and so represents, each cluster.
`measure_pair` measures how far a person's pick is from that representative.

The backend packages (pyproj, and psycopg for the database) are imported only here, so the plain
trajectory builder keeps working without them.
"""

import math
from datetime import datetime, time
from itertools import pairwise
from pathlib import Path

from helpers.similarity_steps.gps_projection_convertion import centre_longitude
from helpers.similarity_steps.route_clustering.matching import routes_match
from models.bounding_box import BoundingBox
from models.similarity import ClusterMember, Polyline, ProjectedPoint
from models.subtrajectory import Subtrajectory
from models.uniformed_trajectories import UniformedTrajectoryPoint
from pyproj import Proj
from services.clustering_service import ClusteringService

FIXTURES = ("porto_sample.csv", "bench_porto.csv")
SOURCES = ("database",) + tuple(f"fixture:{name}" for name in FIXTURES)
SAMPLE_SPACING = 5.0  # Metres between the points used for the average gap.


def load_routes(
    source: str,
    area_a: list[float],
    area_b: list[float],
    epsilon: float,
    start_time: str | None,
    end_time: str | None,
    data_directory: Path,
) -> dict:
    """Return every A-to-B subtrajectory with its cluster, and each cluster's representative."""
    box_a, box_b = _box(area_a, "A"), _box(area_b, "B")
    if not epsilon > 0:
        raise ValueError("ε must be positive")

    kind, _, name = source.partition(":")
    if kind == "database":
        subtrajectories = _from_database(box_a, box_b, _time(start_time), _time(end_time))
    elif kind == "fixture":
        if start_time or end_time:
            raise ValueError("The fixture sources have no time window. Clear the times or use the database.")
        subtrajectories = _from_fixture(data_directory, name, box_a, box_b)
    else:
        raise ValueError(f"Unknown source {source}")
    if not subtrajectories:
        raise ValueError("No subtrajectories go from A to B. Try larger areas or another time window.")

    routes = ClusteringService().find_routes(subtrajectories, epsilon) or []
    routes.sort(key=lambda route: (-route.count, -len(route.members)))
    position = {_identity(path): index for index, path in enumerate(subtrajectories)}
    cluster_of = {
        position[_identity(member)]: index for index, route in enumerate(routes) for member in route.members
    }

    # The clustering projects every point with one projection centred on all of them.
    points = [point for path in subtrajectories for point in path.points]
    return {
        "source": source,
        "epsilon": epsilon,
        "centre": [sum(point.latitude for point in points) / len(points), centre_longitude(points)],
        "subtrajectories": [
            {
                "trajectory_id": path.trajectory_id,
                "cluster": cluster_of[index],
                "points": [[round(p.latitude, 7), round(p.longitude, 7)] for p in path.points],
            }
            for index, path in enumerate(subtrajectories)
        ],
        # Sorted by popularity, so index 0 is the largest cluster.
        "routes": [
            {
                "count": route.count,
                "members": len(route.members),
                # The first member founded the cluster, so its line is the representative.
                "representative": position[_identity(route.members[0])],
            }
            for route in routes
        ],
    }


def measure_pair(pick: list[list[float]], representative: list[list[float]], centre: list[float]) -> dict:
    """Measure a picked subtrajectory against its cluster's representative, in metres.

    The Fréchet distance is the largest gap between two routes when both are followed from start
    to end, the measure the clustering uses, in the clustering's projection around `centre`.
    The average gap says how close they are overall.
    """
    if len(pick) < 2 or len(representative) < 2:
        raise ValueError("Both routes need at least two points")
    latitude, longitude = centre
    projection = Proj(proj="tmerc", lat_0=latitude, lon_0=longitude, ellps="WGS84", units="m")

    def polyline(points: list[list[float]]) -> Polyline:
        xs, ys = projection([lon for _, lon in points], [lat for lat, _ in points])
        return Polyline.from_points([ProjectedPoint(x, y) for x, y in zip(xs, ys, strict=True)])

    if pick == representative:
        return {"frechet_m": 0.0, "average_m": 0.0}  # Bisection would stop just above zero.
    # Same argument order as the clustering: the member first, the representative second.
    mine, theirs = polyline(pick), polyline(representative)
    return {
        "frechet_m": round(frechet_distance(mine, theirs), 1),
        "average_m": round(average_gap(mine, theirs), 1),
    }


def frechet_distance(
    first: Polyline,
    second: Polyline,
    lower: float = 0.0,
    upper: float = math.inf,
    precision: float = 0.1,
) -> float:
    """Bisect the clustering's own Fréchet decision procedure down to `precision` metres."""
    low = max(lower, _lower_bound(first, second))
    if math.isinf(upper):
        upper = max(2 * low, 1.0)
        while not routes_match(first, second, upper):
            low, upper = upper, 2 * upper
    high = upper
    while high - low > precision:
        middle = (low + high) / 2
        if routes_match(first, second, middle):
            high = middle
        else:
            low = middle
    return high


def average_gap(first: Polyline, second: Polyline) -> float:
    """Average distance from points along each route to the other route, both ways."""
    there = [_distance_to(point, second) for point in _samples(first)]
    back = [_distance_to(point, first) for point in _samples(second)]
    return (sum(there) + sum(back)) / (len(there) + len(back))


def _lower_bound(first: Polyline, second: Polyline) -> float:
    """Both routes start together and end together, so neither gap can exceed the distance."""
    return max(
        _gap(first.points[0], second.points[0]),
        _gap(first.points[-1], second.points[-1]),
    )


def _gap(first: ProjectedPoint, second: ProjectedPoint) -> float:
    return math.hypot(first.x - second.x, first.y - second.y)


def _samples(line: Polyline) -> list[ProjectedPoint]:
    points = [line.points[0]]
    for start, end in pairwise(line.points):
        steps = max(1, math.ceil(_gap(start, end) / SAMPLE_SPACING))
        points.extend(
            ProjectedPoint(start.x + (end.x - start.x) * k / steps, start.y + (end.y - start.y) * k / steps)
            for k in range(1, steps + 1)
        )
    return points


def _distance_to(point: ProjectedPoint, line: Polyline) -> float:
    best = math.inf
    for start, (dx, dy, squared) in zip(line.points, line.segment_vectors, strict=False):
        t = 0.0 if squared == 0 else ((point.x - start.x) * dx + (point.y - start.y) * dy) / squared
        t = min(1.0, max(0.0, t))
        best = min(best, math.hypot(start.x + t * dx - point.x, start.y + t * dy - point.y))
    if len(line.points) == 1:
        best = _gap(point, line.points[0])
    return best


def _box(values: list[float], name: str) -> BoundingBox:
    if len(values) != 4 or not all(isinstance(v, int | float) and math.isfinite(v) for v in values):
        raise ValueError(f"Draw area {name} first")
    box = BoundingBox(*map(float, values))
    if box.min_longitude >= box.max_longitude or box.min_latitude >= box.max_latitude:
        raise ValueError(f"Area {name} has no size")
    return box


def _identity(path: Subtrajectory | ClusterMember) -> tuple[int, datetime, datetime]:
    return path.trajectory_id, path.exit_a_time, path.entry_b_time


def _time(value: str | None) -> time | None:
    return time.fromisoformat(value) if value else None


def _inside(point: UniformedTrajectoryPoint, box: BoundingBox) -> bool:
    return (
        box.min_longitude <= point.longitude <= box.max_longitude
        and box.min_latitude <= point.latitude <= box.max_latitude
    )


def _from_database(
    box_a: BoundingBox, box_b: BoundingBox, start: time | None, end: time | None
) -> list[Subtrajectory]:
    # Imported here so the fixture source works without a database tunnel.
    from database.connection import create_db_connection
    from database.repositories.trajectory_repository import TrajectoryRepository
    from models.date_range import DateRange
    from services.subtrajectory_service import SubtrajectoryService

    with create_db_connection() as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        service = SubtrajectoryService(TrajectoryRepository(connection))
        return service.find_subtrajectories(box_a, box_b, DateRange(), start, end)


def _from_fixture(directory: Path, name: str, box_a: BoundingBox, box_b: BoundingBox) -> list[Subtrajectory]:
    """Offline stand-in for the database: whole fixture paths that start in A and end in B."""
    from benchmarks.datasets import fixture_origin, load_prefix, metric_frame
    from pyproj.enums import TransformDirection

    path = directory / name
    if name not in FIXTURES or not path.is_file():
        raise ValueError(f"Fixture {name} is not available")
    transform = metric_frame(fixture_origin(path))
    result = []
    for number, projected in enumerate(load_prefix(path)):
        xs = [p.x for p in projected.projected_points]
        ys = [p.y for p in projected.projected_points]
        lons, lats = transform.transform(xs, ys, direction=TransformDirection.INVERSE)
        moment = projected.exit_a_time
        points = [UniformedTrajectoryPoint(lon, moment, lat) for lon, lat in zip(lons, lats, strict=True)]
        if _inside(points[0], box_a) and _inside(points[-1], box_b):
            result.append(
                Subtrajectory(
                    number, projected.trajectory_id, projected.exit_a_time, projected.entry_b_time, points
                )
            )
    return result
