"""Exploratory: are the splits caused by where traversals cross the borders of A and B?

Clusters the same traversals after cutting the first and last few hundred metres off every polyline and scores
the result with the same pair measures as analyse.py. This is not a change to the system, only a diagnosis.
"""

import json
from datetime import datetime

from analyse import overlap_matrix, score, to_subtrajectories
from common import OUTPUT
from helpers.similarity_steps.gps_projection_convertion import projection
from helpers.similarity_steps.route_clustering.clustering import (
    assign_clusters,
    build_global_grid,
    build_polylines,
    order_by_popularity,
)
from models.similarity import ClusteredSubtrajectory, Polyline, ProjectedPoint

TRIMS = (0, 200, 400)
EPSILONS = (50, 100)
THRESHOLD = 0.8


def _point_at(polyline: Polyline, distance: float) -> ProjectedPoint:
    for i, end in enumerate(polyline.cumulative_lengths[1:]):
        if end >= distance:
            start, length = polyline.cumulative_lengths[i], polyline.segment_lengths[i]
            fraction = 0.0 if length == 0 else (distance - start) / length
            a, b = polyline.points[i], polyline.points[i + 1]
            return ProjectedPoint(a.x + fraction * (b.x - a.x), a.y + fraction * (b.y - a.y))
    return polyline.points[-1]


def trim(polyline: Polyline, metres: float) -> Polyline:
    """The part of the polyline from `metres` after its start to `metres` before its end."""
    total = polyline.total_length
    if metres == 0 or total <= 2 * metres + 1:
        return polyline
    start, end = metres, total - metres
    inner = [
        p for p, at in zip(polyline.points, polyline.cumulative_lengths, strict=True) if start < at < end
    ]
    return Polyline.from_points([_point_at(polyline, start), *inner, _point_at(polyline, end)])


def main() -> None:
    """Cluster with the ends trimmed and score the result."""
    traversals = json.loads((OUTPUT / "traversals.json").read_text())
    matches = json.loads((OUTPUT / "matches.json").read_text())
    lines = [
        "| query | ε (m) | trimmed at each end (m) | clusters | pair precision | pair recall | "
        "top-5 counts |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, items in traversals.items():
        keys = [
            (
                t["trajectory_id"],
                datetime.fromisoformat(t["exit_a_time"]),
                datetime.fromisoformat(t["entry_b_time"]),
            )
            for t in items
        ]
        index_of = {key: i for i, key in enumerate(keys)}
        trajectory_ids = [t["trajectory_id"] for t in items]
        overlaps = overlap_matrix(matches[name])
        projected, _ = projection(to_subtrajectories(items))
        entries = build_polylines(projected)
        for epsilon in EPSILONS:
            for metres in TRIMS:
                trimmed = [ClusteredSubtrajectory(e.member, trim(e.polyline, metres)) for e in entries]
                clusters = assign_clusters(
                    order_by_popularity(trimmed, build_global_grid(trimmed, epsilon)), epsilon
                )
                run = score(clusters, index_of, overlaps, trajectory_ids, THRESHOLD)
                counts = ", ".join(
                    f"{r['shown']}/{r['drove_route']}/{r['drove_route_and_counted']}" for r in run["top5"]
                )
                lines.append(
                    f"| {name} | {epsilon} | {metres} | {run['clusters']} | {run['pair_precision']:.3f} | "
                    f"{run['pair_recall']:.3f} | {counts} |"
                )
    (OUTPUT / "trim_check.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
