"""Steps 3-4: score the system's clusters against the roads the vehicles drove (from map-matching).

Two traversals drove the same route when their matched road paths overlap at least a threshold.
Three properties are tested for each distance tolerance and processing order:
1. One cluster = one route (no merges): pair precision.
2. One route = one cluster (no splits): pair recall.
3. The count shown is right: for the largest clusters, the count shown vs the trajectories that drove
   the roads of the representative.
"""

import json
import time as clock
from collections import Counter
from datetime import datetime
from itertools import combinations
from math import comb

import numpy as np
from common import EPSILONS, OUTPUT, OVERLAP_THRESHOLDS
from helpers.similarity_steps.gps_projection_convertion import projection
from helpers.similarity_steps.route_clustering.clustering import (
    assign_clusters,
    build_global_grid,
    build_polylines,
    order_by_popularity,
)
from helpers.similarity_steps.route_clustering.matching import routes_match
from models.similarity import Cluster
from models.subtrajectory import Subtrajectory
from models.uniformed_trajectories import UniformedTrajectoryPoint


# ---------- the ground truth: road overlap of two map-matched traversals ----------
def overlap(p: dict, q: dict, length_p: float, length_q: float) -> float:
    """Shared driven length divided by the longer of the two paths."""
    if len(p) > len(q):
        p, q = q, p
    shared = sum(min(metres, q[edge]) for edge, metres in p.items() if edge in q)
    return shared / max(length_p, length_q)


# ---------- the system's clusters ----------
def to_subtrajectories(items: list[dict]) -> list[Subtrajectory]:
    """Rebuild the subtrajectories from the exported JSON."""
    return [
        Subtrajectory(
            subtrajectory_id=i,
            trajectory_id=t["trajectory_id"],
            exit_a_time=datetime.fromisoformat(t["exit_a_time"]),
            entry_b_time=datetime.fromisoformat(t["entry_b_time"]),
            points=[
                UniformedTrajectoryPoint(
                    longitude=lon, latitude=lat, point_timestamp=datetime.fromisoformat(ts)
                )
                for lon, lat, ts in t["points"]
            ],
        )
        for i, t in enumerate(items)
    ]


def labels_of(clusters: list[Cluster], keys: list[tuple]) -> list[int]:
    """Cluster number of each traversal, in the input order."""
    cluster_of = {}
    for number, cluster in enumerate(clusters):
        for member in cluster.members:
            cluster_of[(member.trajectory_id, member.exit_a_time, member.entry_b_time)] = number
    return [cluster_of[key] for key in keys]


def brute_force(entries, epsilon) -> list[Cluster]:
    """The leader algorithm without the start-point grid and the cheap checks.

    Every representative is tried in turn.
    """
    clusters: list[Cluster] = []
    for entry in entries:
        cluster = next((c for c in clusters if routes_match(entry.polyline, c.representative, epsilon)), None)
        if cluster is None:
            clusters.append(Cluster(representative=entry.polyline, members=[entry.member]))
        else:
            cluster.members.append(entry.member)
    return clusters


# ---------- scores ----------
def overlap_matrix(matches: list[dict]) -> np.ndarray:
    """Road overlap of every pair of traversals."""
    paths = [{(u, v): m for u, v, m in match["edges"]} for match in matches]
    lengths = [sum(path.values()) for path in paths]
    n = len(paths)
    result = np.eye(n)
    for i, j in combinations(range(n), 2):
        result[i, j] = result[j, i] = overlap(paths[i], paths[j], lengths[i], lengths[j])
    return result


def score(
    clusters: list[Cluster], index_of: dict, overlaps: np.ndarray, trajectory_ids: list[int], threshold: float
) -> dict:
    """Pair-based scores: no grouping of the ground truth is needed, only the road overlap of each pair."""
    n = len(trajectory_ids)
    label = np.empty(n, dtype=int)
    for number, cluster in enumerate(clusters):
        for member in cluster.members:
            label[index_of[_key(member)]] = number
    upper = np.triu_indices(n, k=1)
    together = (label[:, None] == label[None, :])[upper]
    same_road = (overlaps >= threshold)[upper]

    # 1. No merges: pairs in the same cluster should have driven the same roads.
    precision = (together & same_road).sum() / together.sum() if together.sum() else 1.0
    # 2. No splits: pairs that drove the same roads should be in the same cluster.
    recall = (together & same_road).sum() / same_road.sum() if same_road.sum() else 1.0

    # 3. Counts: for the five largest clusters, compare the count shown with the trajectories that drove
    #    the roads of the line drawn (the representative), inside or outside the cluster.
    largest = sorted(clusters, key=lambda c: -len({m.trajectory_id for m in c.members}))[:5]
    rows = []
    for cluster in largest:
        members = [index_of[_key(m)] for m in cluster.members]
        representative = members[0]
        drove_it = [i for i in range(n) if overlaps[representative, i] >= threshold]
        shown = len({trajectory_ids[i] for i in members})
        true = len({trajectory_ids[i] for i in drove_it})
        inside = len({trajectory_ids[i] for i in drove_it if label[i] == label[representative]})
        rows.append({"shown": shown, "drove_route": true, "drove_route_and_counted": inside})
    return {
        "clusters": len(clusters),
        "pair_precision": float(precision),
        "pair_recall": float(recall),
        "top5": rows,
    }


def _key(member) -> tuple:
    return (member.trajectory_id, member.exit_a_time, member.entry_b_time)


def main() -> None:
    """Cluster every query and score the result."""
    traversals = json.loads((OUTPUT / "traversals.json").read_text())
    matches = json.loads((OUTPUT / "matches.json").read_text())
    report: dict = {"queries": {}}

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
        projected, _ = projection(to_subtrajectories(items))
        entries = build_polylines(projected)
        overlaps = overlap_matrix(matches[name])
        upper = overlaps[np.triu_indices(len(items), k=1)]
        query = {
            "n": len(items),
            "pairs": int(upper.size),
            "pairs_same_road": {th: int((upper >= th).sum()) for th in OVERLAP_THRESHOLDS},
            "runs": {},
            "order_agreement": {},
            "grid_check": {},
        }

        for epsilon in EPSILONS:
            ordered = order_by_popularity(entries, build_global_grid(entries, epsilon))
            runs = {
                "popularity": assign_clusters(ordered, epsilon),
                "database": assign_clusters(entries, epsilon),
            }
            for order, clusters in runs.items():
                for th in OVERLAP_THRESHOLDS:
                    query["runs"][f"{epsilon}|{order}|{th}"] = score(
                        clusters, index_of, overlaps, trajectory_ids, th
                    )
            labels = {order: labels_of(clusters, keys) for order, clusters in runs.items()}
            query["order_agreement"][epsilon] = adjusted_rand_index(labels["popularity"], labels["database"])

            # The start-point grid and the cheap checks must not change the result, only the work.
            start = clock.perf_counter()
            fast = assign_clusters(ordered, epsilon)
            fast_seconds = clock.perf_counter() - start
            start = clock.perf_counter()
            slow = brute_force(ordered, epsilon)
            slow_seconds = clock.perf_counter() - start
            query["grid_check"][epsilon] = {
                "identical": labels_of(fast, keys) == labels_of(slow, keys),
                "seconds_with_checks": fast_seconds,
                "seconds_brute_force": slow_seconds,
            }
        report["queries"][name] = query
        print(f"{name} done")

    (OUTPUT / "results.json").write_text(json.dumps(report, indent=1, default=str))
    write_markdown(report)


def adjusted_rand_index(a: list[int], b: list[int]) -> float:
    """Agreement between two clusterings: 1 = identical, about 0 = random."""
    pairs = Counter(zip(a, b, strict=True))
    sum_cells = sum(comb(n, 2) for n in pairs.values())
    sum_a = sum(comb(n, 2) for n in Counter(a).values())
    sum_b = sum(comb(n, 2) for n in Counter(b).values())
    expected = sum_a * sum_b / comb(len(a), 2)
    maximum = (sum_a + sum_b) / 2
    return 1.0 if maximum == expected else (sum_cells - expected) / (maximum - expected)


def write_markdown(report: dict) -> None:
    """Write the results as Markdown tables."""
    lines = [
        "# Cluster validation results",
        "",
        "Pair precision: share of pairs in the same cluster whose matched roads overlap at least the "
        "threshold (1 = no merges).",
        "Pair recall: share of pairs whose roads overlap at least the threshold that are in the same "
        "cluster (1 = no splits).",
        "Top-5 counts: (count shown, trajectories that drove the representative's roads, "
        "of those counted in the cluster).",
        "",
    ]
    for name, query in report["queries"].items():
        lines += [f"## {name} ({query['n']} traversals, {query['pairs']} pairs)", ""]
        for th, count in query["pairs_same_road"].items():
            lines.append(f"- Pairs whose roads overlap ≥ {th}: {count} ({100 * count / query['pairs']:.1f}%)")
        lines += [
            "",
            "| ε (m) | order | overlap | clusters | pair precision | pair recall | top-5 counts |",
            "|---|---|---|---|---|---|---|",
        ]
        for key, run in query["runs"].items():
            eps, order, th = key.split("|")
            counts = ", ".join(
                f"{r['shown']}/{r['drove_route']}/{r['drove_route_and_counted']}" for r in run["top5"]
            )
            lines.append(
                f"| {eps} | {order} | {th} | {run['clusters']} | {run['pair_precision']:.3f} | "
                f"{run['pair_recall']:.3f} | {counts} |"
            )
        lines += [
            "",
            "Agreement between popularity and database order (Adjusted Rand Index, 1 = identical):",
            "",
        ]
        for eps, ari in query["order_agreement"].items():
            lines.append(f"- ε = {eps} m: {ari:.3f}")
        lines += ["", "Start-point grid and checks vs trying every representative:", ""]
        for eps, check in query["grid_check"].items():
            lines.append(
                f"- ε = {eps} m: identical clusters: {check['identical']}, "
                f"{check['seconds_with_checks']:.3f} s vs {check['seconds_brute_force']:.3f} s"
            )
        lines.append("")
    (OUTPUT / "results.md").write_text("\n".join(lines))


if __name__ == "__main__":
    main()
