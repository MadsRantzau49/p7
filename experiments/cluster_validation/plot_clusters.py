"""Step 5: draw the largest clusters of one query for several distance tolerances, for a visual check.

One panel per cluster, so clusters on the same corridor do not hide each other. Grey lines are all traversals,
thin coloured lines the members of the cluster and the thick line its representative.
Areas A and B are outlined.
"""

import json
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from analyse import to_subtrajectories
from common import OUTPUT, QUERIES
from helpers.similarity_steps.gps_projection_convertion import projection
from helpers.similarity_steps.route_clustering.clustering import (
    assign_clusters,
    build_global_grid,
    build_polylines,
    order_by_popularity,
)

COLOURS = ["#257de0", "#f47230", "#00b894", "#6a4ce2"]  # categorical slots of the dataviz reference palette
CLUSTERS_SHOWN = 4


def _xy(polyline):
    return [p.x for p in polyline.points], [p.y for p in polyline.points]


def _box(ax, transformer, box):
    west, south, east, north = box
    xs, ys = transformer([west, east, east, west, west], [south, south, north, north, south])
    ax.plot(xs, ys, color="#666666", linewidth=0.8, linestyle="--", zorder=4)


def main(name: str = "porto_10_14", epsilons=(50, 100, 200)) -> None:
    """Draw the largest clusters of one query."""
    items = json.loads((OUTPUT / "traversals.json").read_text())[name]
    area_a, area_b, _ = QUERIES[name]
    projected, transformer = projection(to_subtrajectories(items))
    entries = build_polylines(projected)
    line_of = {
        (e.member.trajectory_id, e.member.exit_a_time, e.member.entry_b_time): e.polyline for e in entries
    }
    # Show the two areas with a margin, so a few long detours do not shrink the drawing.
    corners = [transformer([box[0], box[2]], [box[1], box[3]]) for box in (area_a, area_b)]
    xs = [x for c in corners for x in c[0]]
    ys = [y for c in corners for y in c[1]]
    xlim = (min(xs) - 1500, max(xs) + 1500)
    ylim = (min(ys) - 700, max(ys) + 700)

    fig, axes = plt.subplots(
        len(epsilons), CLUSTERS_SHOWN, figsize=(3.2 * CLUSTERS_SHOWN, 4.0 * len(epsilons)), squeeze=False
    )
    for row, epsilon in zip(axes, epsilons, strict=True):
        clusters = assign_clusters(order_by_popularity(entries, build_global_grid(entries, epsilon)), epsilon)
        largest = sorted(clusters, key=lambda c: -len({m.trajectory_id for m in c.members}))[:CLUSTERS_SHOWN]
        for rank, (ax, cluster, colour) in enumerate(zip(row, largest, COLOURS, strict=True), start=1):
            for entry in entries:
                ax.plot(*_xy(entry.polyline), color="#e2e2e2", linewidth=0.5, zorder=1)
            for member in cluster.members:
                key = (member.trajectory_id, member.exit_a_time, member.entry_b_time)
                ax.plot(*_xy(line_of[key]), color=colour, linewidth=0.6, alpha=0.45, zorder=2)
            ax.plot(*_xy(cluster.representative), color="#191919", linewidth=1.6, zorder=3)
            _box(ax, transformer, area_a)
            _box(ax, transformer, area_b)
            count = len({m.trajectory_id for m in cluster.members})
            ax.set_title(
                f"ε = {epsilon} m, cluster {rank}: {count} trajectories", fontsize=9, color="#191919"
            )
            ax.set_xlim(*xlim)
            ax.set_ylim(*ylim)
            ax.set_aspect("equal")
            ax.set_xticks([])
            ax.set_yticks([])
            for spine in ax.spines.values():
                spine.set_color("#d0d0d0")
    if len(epsilons) > 1:  # a single row is meant for the report, where the caption explains it
        fig.suptitle(
            f"{name}: the {CLUSTERS_SHOWN} largest clusters (popularity order). Coloured: members, "
            "black: representative, grey: all traversals, dashed: areas A and B",
            fontsize=9,
            color="#666666",
        )
    fig.tight_layout()
    suffix = "" if tuple(epsilons) == (50, 100, 200) else "_" + "_".join(str(e) for e in epsilons)
    path = OUTPUT / f"clusters_{name}{suffix}.png"
    fig.savefig(path, dpi=150)
    print(path)


if __name__ == "__main__":
    # Usage: python plot_clusters.py [query] [epsilon ...]
    main(*sys.argv[1:2], *([tuple(int(e) for e in sys.argv[2:])] if len(sys.argv) > 2 else []))
