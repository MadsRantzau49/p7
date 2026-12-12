from datetime import time, timedelta
from statistics import mean, median

from database.connection import create_db_connection
from database.repositories.trajectory_repository import TrajectoryRepository
from helpers.similarity_steps.gps_projection_convertion import projection
from helpers.similarity_steps.route_clustering.clustering import build_polylines
from models.bounding_box import BoundingBox
from models.date_range import DateRange
from models.subtrajectory import Subtrajectory
from models.uniformed_trajectories import UniformedTrajectoryPoint
from services.subtrajectory_service import SubtrajectoryService

from benchmarks.route_quality import CASES, EPSILONS, HOURS, _popular, _sizes, check_traversals

# Steps of 15 s: 15, 30, 60, 90, 120 and 165 s.
SWEEP = (1, 2, 4, 6, 8, 11)
SAMPLE = timedelta(seconds=15)
CITY = "Porto"


def print_beijing_intervals(service) -> None:
    """Median time between consecutive points of the Beijing traversals, without the area crossings."""
    a, b = CASES["Beijing"]
    for hour in HOURS:
        paths = service.find_subtrajectories(
            BoundingBox(*a), BoundingBox(*b), DateRange(), time(hour), time(hour + 4)
        )
        check_traversals("Beijing", hour, paths)
        gaps = [
            (later.point_timestamp - earlier.point_timestamp).total_seconds()
            for path in paths
            for earlier, later in zip(path.points[1:-2], path.points[2:-1], strict=True)
        ]
        print(f"Beijing {hour}:00–{hour + 4}:00, median interval {median(gaps):g} s over {len(gaps)} gaps")


def trip_starts(conn, paths) -> dict[int, object]:
    """Start time of each trip, which anchors the sampling grid."""
    ids = sorted({p.trajectory_id for p in paths})
    rows = conn.execute(
        "SELECT trajectory_id, startTimestamp(trip) FROM public.trajectories WHERE trajectory_id = ANY(%s)",
        (ids,),
    ).fetchall()
    return dict(rows)


def _position(points, moment) -> UniformedTrajectoryPoint:
    """Linear interpolation in time between the recorded points, as MobilityDB does."""
    for a, b in zip(points, points[1:], strict=False):
        if a.point_timestamp <= moment <= b.point_timestamp:
            span = (b.point_timestamp - a.point_timestamp).total_seconds()
            f = (moment - a.point_timestamp).total_seconds() / span if span else 0.0
            return UniformedTrajectoryPoint(
                a.longitude + f * (b.longitude - a.longitude),
                moment.astimezone(a.point_timestamp.tzinfo),
                a.latitude + f * (b.latitude - a.latitude),
            )
    raise ValueError("Moment outside the traversal")


def thin_after(paths, starts, step: int, offset: int) -> list[Subtrajectory]:
    """Keep each traversal's crossings and its positions on the grid strictly between them."""
    period = step * SAMPLE
    thinned = []
    for path in paths:
        first, last = path.points[0], path.points[-1]
        grid = starts[path.trajectory_id] + offset * SAMPLE
        k = max((first.point_timestamp - grid) // period + 1, 0)
        moment = grid + k * period
        interior = []
        while moment < last.point_timestamp:
            if moment > first.point_timestamp:
                interior.append(_position(path.points, moment))
            moment += period
        thinned.append(
            Subtrajectory(
                path.subtrajectory_id,
                path.trajectory_id,
                path.exit_a_time,
                path.entry_b_time,
                [first, *interior, last],
            )
        )
    return thinned


def cluster_row(paths, epsilon) -> dict[str, float]:
    """Cluster count, singletons and coverage of the largest clusters, as in route_quality.py."""
    n = len(paths)
    sizes = _sizes(_popular(build_polylines(projection(paths)[0]), epsilon), n)
    singletons = sizes.count(1)
    return {
        "clusters": len(sizes),
        "singletons": singletons,
        "pct_clusters": 100 * singletons / len(sizes),
        "singleton_share": 100 * singletons / n,
        **{f"top{k}": 100 * sum(sizes[:k]) / n for k in (1, 3, 5)},
    }


def summarise(runs) -> None:
    """Print the means over all offsets, with the range of the cluster count."""
    results: dict[float, list[dict[str, float]]] = {e: [] for e in EPSILONS}
    for paths in runs:
        for epsilon in EPSILONS:
            results[epsilon].append(cluster_row(paths, epsilon))
    print("ε(m) total clusters (min–max) singletons % of clusters singleton share %  top1%  top3%  top5%")
    for epsilon in EPSILONS:
        rows = results[epsilon]
        clusters = [r["clusters"] for r in rows]
        print(
            f"{epsilon:4} {mean(clusters):14.1f} ({min(clusters)}–{max(clusters)})"
            f" {mean(r['singletons'] for r in rows):10.1f}"
            f" {mean(r['pct_clusters'] for r in rows):13.2f}"
            f" {mean(r['singleton_share'] for r in rows):18.2f}"
            + "".join(f" {mean(r[f'top{k}'] for r in rows):6.2f}" for k in (1, 3, 5))
        )


def run() -> None:
    """Cluster the thinned traversals at every interval."""
    a, b = CASES[CITY]
    box_a, box_b = BoundingBox(*a), BoundingBox(*b)
    with create_db_connection() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        service = SubtrajectoryService(TrajectoryRepository(conn))
        print_beijing_intervals(service)
        for hour in HOURS:
            full = service.find_subtrajectories(box_a, box_b, DateRange(), time(hour), time(hour + 4))
            check_traversals(CITY, hour, full)
            starts = trip_starts(conn, full)
            for step in SWEEP:
                print(
                    f"\n{CITY} {hour}:00–{hour + 4}:00, {len(full)} traversals,"
                    f" every {step * 15} s, {step} offsets"
                )
                print("Means over offsets. Coverage is the percentage of all traversals.")
                summarise([thin_after(full, starts, step, offset) for offset in range(step)])


if __name__ == "__main__":
    run()
