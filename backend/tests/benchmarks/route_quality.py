"""On the NF1 VM: PYTHONPATH=backend/src python backend/tests/benchmarks/route_quality.py"""

from datetime import time
from statistics import median

from database.connection import create_db_connection
from database.repositories.trajectory_repository import TrajectoryRepository
from helpers.similarity_steps.gps_projection_convertion import projection
from helpers.similarity_steps.route_clustering.clustering import (
    assign_clusters,
    build_global_grid,
    build_polylines,
    order_by_popularity,
)
from models.bounding_box import BoundingBox
from models.date_range import DateRange
from services.subtrajectory_service import SubtrajectoryService

# Narrow A and B from benchmark.py at 65d49d5. Expected (traversals, points) from NF1.
EPSILONS = (50, 100, 200, 1000)
CASES = {
    "Porto": (
        (-8.63903045654297, 41.17012603929165, -8.60435485839844, 41.18692242290296),
        (-8.621864318847658, 41.11893512913006, -8.588218688964846, 41.12617667363367),
        {10: (323, 13231), 15: (330, 14160)},
    ),
    "Beijing": (
        (116.398, 39.897, 116.415, 39.91),
        (116.43, 39.923, 116.449, 39.94),
        {10: (2179, 65570), 15: (2742, 82193)},
    ),
}


def _sizes(clusters, n):
    sizes = sorted((len(c.members) for c in clusters), reverse=True)
    assert sum(sizes) == n
    return sizes


def _print_result(eps, order, clusters, n):
    sizes = _sizes(clusters, n)
    singletons = sizes.count(1)
    top = " ".join(f"{100 * sum(sizes[:k]) / n:6.2f}" for k in (1, 3, 5))
    print(
        f"{eps:4} {order:10} {len(sizes):14} {singletons:10} {100 * singletons / len(sizes):13.2f}"
        f" {top} {median(sizes):6g}"
    )


def _popular(entries, epsilon):
    ranked = order_by_popularity(entries, build_global_grid(entries, epsilon))
    return assign_clusters(ranked, epsilon)


def _anchors(clusters):
    # Both orders use the same entries. Identify a traversal by its member, not the cluster index.
    return {id(m): id(c.members[0]) for c in clusters for m in c.members}


def run():
    """Sweep tolerance on the four full NF1 queries; compare order at the default tolerance."""
    with create_db_connection() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        service = SubtrajectoryService(TrajectoryRepository(conn))
        for city, (a, b, expected) in CASES.items():
            for hour, workload in expected.items():
                paths = service.find_subtrajectories(
                    BoundingBox(*a), BoundingBox(*b), DateRange(), time(hour), time(hour + 4)
                )
                n = len(paths)
                if (n, sum(len(p.points) for p in paths)) != workload:
                    raise ValueError(f"{city} {hour}: extraction does not match NF1")
                projected, _ = projection(paths)
                entries = build_polylines(projected)
                print(f"\n{city} {hour}:00–{hour + 4}:00, {n} traversals")
                print("Coverage is the percentage of all traversals in the largest 1, 3 or 5 clusters.")
                print(
                    "ε(m) order      total clusters singletons % of clusters"
                    "  top1%  top3%  top5% median"
                )
                for eps in EPSILONS:
                    clusters = _popular(entries, eps)
                    _print_result(eps, "popularity", clusters, n)
                    if eps == 100 and hour == 10:
                        baseline = assign_clusters(entries, eps)
                        pop, db = _anchors(clusters), _anchors(baseline)
                        assert len(pop) == n and pop.keys() == db.keys()
                        changed = sum(pop[m] != db[m] for m in pop)
                        _print_result(eps, "database", baseline, n)
                        print(f"     {changed} of {n} traversals changed anchor.")


if __name__ == "__main__":
    run()
