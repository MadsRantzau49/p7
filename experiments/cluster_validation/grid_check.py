"""Does the start-point grid with the cheap checks change the clusters, and how much work does it save?

Runs on the four NF1 queries (Porto and Beijing), reading the traversals through the database like
export_traversals.py. Compares assign_clusters with a plain leader algorithm that tries every representative.
"""

import time as clock
from datetime import time

from analyse import brute_force
from common import OUTPUT
from database.connection import create_db_connection
from database.repositories.trajectory_repository import TrajectoryRepository
from helpers.similarity_steps.gps_projection_convertion import projection
from helpers.similarity_steps.route_clustering.clustering import (
    assign_clusters,
    build_global_grid,
    build_polylines,
    order_by_popularity,
)
from helpers.similarity_steps.route_clustering.matching import MatchingCounts, routes_match
from models.bounding_box import BoundingBox
from models.date_range import DateRange
from models.similarity import Cluster
from services.subtrajectory_service import SubtrajectoryService

EPSILON = 100
CASES = {
    "Porto": (
        (-8.63903045654297, 41.17012603929165, -8.60435485839844, 41.18692242290296),
        (-8.621864318847658, 41.11893512913006, -8.588218688964846, 41.12617667363367),
    ),
    "Beijing": ((116.398, 39.897, 116.415, 39.91), (116.43, 39.923, 116.449, 39.94)),
}


def counted_brute_force(entries, epsilon, counts):
    """The plain leader algorithm, counting the work done."""
    clusters: list[Cluster] = []
    for entry in entries:
        cluster = next(
            (c for c in clusters if routes_match(entry.polyline, c.representative, epsilon, counts)), None
        )
        if cluster is None:
            clusters.append(Cluster(representative=entry.polyline, members=[entry.member]))
        else:
            cluster.members.append(entry.member)
    return clusters


def signature(clusters):
    """The members of every cluster, in order, for comparing two clusterings."""
    return [[(m.trajectory_id, m.exit_a_time, m.entry_b_time) for m in c.members] for c in clusters]


def main() -> None:
    """Compare the clustering with and without the start-point grid on every query."""
    lines = [
        f"ε = {EPSILON} m, popularity order. "
        "Calls = representatives compared (each starts with the endpoint check); "
        "full checks = comparisons that passed it and ran the free-space diagram.",
        "",
        "| query | traversals | clusters | identical | calls with grid | without | "
        "full checks with grid | without | "
        "time with grid (s) | without (s) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    with create_db_connection() as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        service = SubtrajectoryService(TrajectoryRepository(connection))
        for city, (area_a, area_b) in CASES.items():
            for hour in (10, 15):
                subtrajectories = service.find_subtrajectories(
                    BoundingBox(*area_a), BoundingBox(*area_b), DateRange(), time(hour), time(hour + 4)
                )
                projected, _ = projection(subtrajectories)
                entries = order_by_popularity(
                    build_polylines(projected), build_global_grid(build_polylines(projected), EPSILON)
                )
                with_grid, without_grid = MatchingCounts(), MatchingCounts()
                start = clock.perf_counter()
                fast = assign_clusters(entries, EPSILON, with_grid)
                fast_seconds = clock.perf_counter() - start
                start = clock.perf_counter()
                slow = counted_brute_force(entries, EPSILON, without_grid)
                slow_seconds = clock.perf_counter() - start
                assert signature(slow) == signature(brute_force(entries, EPSILON))
                lines.append(
                    f"| {city} {hour}-{hour + 4} | {len(entries)} | {len(fast)} | "
                    f"{signature(fast) == signature(slow)} | "
                    f"{with_grid.comparisons} | {without_grid.comparisons} | {with_grid.free_space_runs} | "
                    f"{without_grid.free_space_runs} | {fast_seconds:.2f} | {slow_seconds:.2f} |"
                )
                print(lines[-1], flush=True)
    (OUTPUT / "grid_check.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
