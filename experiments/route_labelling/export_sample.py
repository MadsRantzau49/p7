"""Export a random sample of Porto traversals for hand-labelling.

Route-difference experiment: a person labels which bridge each sampled traversal uses to cross
the Douro, without seeing any clusters. score.py then compares those labels with the clusters the
system makes at several distance tolerances.

Run from the repository root with the database tunnel open:
    venv/bin/python experiments/route_labelling/export_sample.py
"""

import json
import logging
import math
import random
import statistics
import sys
from datetime import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "backend/src"))

import psycopg  # noqa: E402
from database.repositories.trajectory_repository import TrajectoryRepository  # noqa: E402
from helpers.similarity_steps.gps_projection_convertion import projection  # noqa: E402
from helpers.similarity_steps.route_clustering.clustering import (  # noqa: E402
    assign_clusters,
    build_global_grid,
    build_polylines,
    order_by_popularity,
)
from models.bounding_box import BoundingBox  # noqa: E402
from models.date_range import DateRange  # noqa: E402
from services.subtrajectory_service import build_subtrajectory  # noqa: E402

DSN = "host=localhost port=15432 dbname=p7 user=postgres options='-c TimeZone=UTC'"
EPSILONS = (50, 100, 200, 1000)
SAMPLE_SIZE = 50
SEED = 20261207
DEPARTURE = (time(10), time(14))
OUT = HERE / "output"

# The same boxes as benchmark.py and Table 7.1: (west, south, east, north).
AREAS = {
    "small": (
        (-8.63903045654297, 41.17012603929165, -8.60435485839844, 41.18692242290296),
        (-8.621864318847658, 41.11893512913006, -8.588218688964846, 41.12617667363367),
    ),
    "large": (
        (-8.658943176269533, 41.16185546825105, -8.561439514160158, 41.188472641161425),
        (-8.652420043945314, 41.12048695593398, -8.561782836914064, 41.14246722711796),
    ),
}
PREFIX = {"small": "S", "large": "L"}


def extract(connection, box_a, box_b):
    """Return the traversals from A to B that leave A between 10:00 and 14:00 local time, on any date."""
    repository = TrajectoryRepository(connection)
    area_a, area_b = BoundingBox(*box_a), BoundingBox(*box_b)
    traversals = []
    with repository.stream_subtrajectories(area_a, area_b, None, None, *DEPARTURE) as rows:
        for row in rows:
            traversal = build_subtrajectory(row, DateRange(), len(traversals) + 1)
            if traversal is not None:
                traversals.append(traversal)
    return traversals


def key(trajectory_id, exit_a_time):
    """One traversal is identified by its trajectory and the moment it left A."""
    return f"{trajectory_id}@{exit_a_time.isoformat()}"


def cluster_ids(traversals, epsilon):
    """Cluster exactly as ClusteringService.find_routes does and return traversal key -> cluster number."""
    projected, _ = projection(traversals)
    entries = build_polylines(projected)
    entries = order_by_popularity(entries, build_global_grid(entries, epsilon))
    clusters = assign_clusters(entries, epsilon)
    return {
        key(member.trajectory_id, member.exit_a_time): number
        for number, cluster in enumerate(clusters)
        for member in cluster.members
    }


def metres(first, second):
    """Haversine distance between two GPS points."""
    lat1, lat2 = math.radians(first.latitude), math.radians(second.latitude)
    dlat = lat2 - lat1
    dlon = math.radians(second.longitude - first.longitude)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def percentile(values, share):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))]


def page(sample, areas):
    """Self-contained labelling page: one traversal at a time, no cluster information."""
    template = (HERE / "labelling_template.html").read_text(encoding="utf-8")
    data = json.dumps({"traversals": sample, "areas": areas})
    return template.replace("/*DATA*/null", data)


def main():
    logging.disable(logging.INFO)
    OUT.mkdir(exist_ok=True)
    sample, hidden, summary = [], {}, []

    with psycopg.connect(DSN) as connection:
        for name, (box_a, box_b) in AREAS.items():
            traversals = extract(connection, box_a, box_b)
            by_epsilon = {epsilon: cluster_ids(traversals, epsilon) for epsilon in EPSILONS}

            sizes = {}
            for epsilon, ids in by_epsilon.items():
                counts = {}
                for number in ids.values():
                    counts[number] = counts.get(number, 0) + 1
                sizes[epsilon] = counts
                singletons = sum(1 for size in counts.values() if size == 1)
                summary.append(
                    f"{name}: n={len(traversals)}, eps={epsilon} m: clusters={len(counts)}, "
                    f"singleton clusters={singletons}"
                )

            exits = [metres(t.points[0], t.points[1]) for t in traversals]
            entries = [metres(t.points[-2], t.points[-1]) for t in traversals]
            summary.append(
                f"{name}: interpolated piece at the A exit: median {statistics.median(exits):.0f} m, "
                f"p90 {percentile(exits, 0.9):.0f} m. At the B entry: median {statistics.median(entries):.0f} m, "
                f"p90 {percentile(entries, 0.9):.0f} m"
            )

            rng = random.Random(f"{SEED}-{name}")
            for number, traversal in enumerate(rng.sample(traversals, SAMPLE_SIZE), start=1):
                label_id = f"{PREFIX[name]}{number:02d}"
                traversal_key = key(traversal.trajectory_id, traversal.exit_a_time)
                sample.append(
                    {
                        "id": label_id,
                        "areas": name,
                        "trajectory_id": traversal.trajectory_id,
                        "exit_a_time": traversal.exit_a_time.isoformat(),
                        "entry_b_time": traversal.entry_b_time.isoformat(),
                        "points": [[round(p.latitude, 6), round(p.longitude, 6)] for p in traversal.points],
                    }
                )
                hidden[label_id] = {
                    "areas": name,
                    "key": traversal_key,
                    "clusters": {str(e): by_epsilon[e][traversal_key] for e in EPSILONS},
                    "cluster_sizes": {str(e): sizes[e][by_epsilon[e][traversal_key]] for e in EPSILONS},
                }

    areas = {name: {"a": list(a), "b": list(b)} for name, (a, b) in AREAS.items()}
    (OUT / "sample.json").write_text(json.dumps(sample, indent=1), encoding="utf-8")
    (OUT / "hidden_clusters.json").write_text(json.dumps(hidden, indent=1), encoding="utf-8")
    (OUT / "labelling.html").write_text(page(sample, areas), encoding="utf-8")
    (OUT / "summary.txt").write_text("\n".join(summary) + "\n", encoding="utf-8")

    labels = OUT / "labels.csv"
    if not labels.exists():  # never overwrite labels that have already been made
        labels.write_text(
            "id,areas,bridge,note\n" + "".join(f"{item['id']},{item['areas']},,\n" for item in sample),
            encoding="utf-8",
        )

    print("\n".join(summary))
    print(f"\nWrote {len(sample)} traversals to {OUT}. Open labelling.html to label.")
    print("Do not open hidden_clusters.json until the labelling is finished.")


if __name__ == "__main__":
    main()
