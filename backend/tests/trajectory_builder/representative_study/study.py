"""Build and score the representative-route study.

A study is a set of tasks. Each task is one cluster the algorithm produced for one A-to-B
search at one Fréchet epsilon. A participant sees the cluster's trips as faint background and
picks one of a few numbered candidate routes: the algorithm's representative and the most
central trips that are at least a minimum Fréchet distance from it and from each other, so the
representative competes with the strongest different routes in the cluster.

The study only calls the clustering; it never changes it. Clusters and representatives come from
ClusteringService.find_routes, the same call the app's search endpoint makes, and each route's
representative is identified by matching its returned points against the cluster's own trips.
"""

from __future__ import annotations

import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import combinations
from random import Random
from typing import Any

from helpers.similarity_steps.gps_projection_convertion import projection
from helpers.similarity_steps.route_clustering.clustering import build_polylines
from helpers.similarity_steps.route_clustering.matching import routes_match
from models.similarity import Polyline, ProjectedPoint, Route
from models.subtrajectory import Subtrajectory
from services.clustering_service import ClusteringService

STUDY_FORMAT = "representative-study/2"
# Participants tick every route they accept and may mark one of them as the best.
ANSWERS_FORMAT = "representative-study-answers/3"
# Earlier pages asked for exactly one route; those answers are still analysed as picks.
PICK_ANSWERS_FORMAT = "representative-study-answers/2"
COORDINATE_DECIMALS = 6  # About 0.1 m.
DISTANCE_PRECISION = 0.1  # Metres.
SAMPLES_PER_ROUTE = 48
CENTRALITY_SAMPLES = 16  # Must divide SAMPLES_PER_ROUTE.
# The service projects to metres and back, which moves a point by far less than this (about 1 cm).
SAME_POINT_DEGREES = 1e-7

Samples = list[tuple[float, float]]


@dataclass(frozen=True)
class TaskLimits:
    """Which clusters become tasks and what a participant sees in each.

    The largest clusters with at least min_size trips become tasks, up to max_clusters per
    epsilon. Clusters larger than max_shown are drawn as a random sample of that many trips,
    always including the representative. Each task offers up to `candidates` routes whose
    Fréchet distance to each other is more than separation_m: the same measure as epsilon, so
    with epsilon 100 m a route 20 to 50 m from the representative can be offered.
    """

    min_size: int = 3
    max_shown: int = 150
    max_clusters: int = 5
    candidates: int = 4
    separation_m: float = 20


def frechet_distance(first: Polyline, second: Polyline, precision: float = DISTANCE_PRECISION) -> float:
    """Continuous Fréchet distance in metres, found by bisecting the clustering's own decision test."""
    low = max(
        _gap(first.points[0], second.points[0]),
        _gap(first.points[-1], second.points[-1]),
    )
    # The endpoints alone give a lower bound; it is often the answer for near-identical routes.
    if routes_match(first, second, low):
        return low
    high = max(2 * low, 1.0)
    while not routes_match(first, second, high):
        low, high = high, 2 * high
    while high - low > precision:
        middle = (low + high) / 2
        if routes_match(first, second, middle):
            high = middle
        else:
            low = middle
    return high


def _gap(first: ProjectedPoint, second: ProjectedPoint) -> float:
    return math.hypot(first.x - second.x, first.y - second.y)


def resample(line: Polyline, count: int = SAMPLES_PER_ROUTE) -> Samples:
    """Points spread evenly along a route by distance travelled, start and end included."""
    points, cumulative = line.points, line.cumulative_lengths
    total = line.total_length
    if total == 0:
        return [(points[0].x, points[0].y)] * count
    samples = []
    segment = 0
    for step in range(count):
        target = total * step / (count - 1)
        while segment < line.segment_count - 1 and cumulative[segment + 1] < target:
            segment += 1
        length = line.segment_lengths[segment]
        t = (target - cumulative[segment]) / length if length else 0.0
        start, end = points[segment], points[segment + 1]
        samples.append((start.x + t * (end.x - start.x), start.y + t * (end.y - start.y)))
    return samples


def average_gap(first: Samples, second: Samples, window: int = 8) -> float:
    """Mean distance from each route to the nearest point of the other, both ways, in metres.

    Fréchet distance is the single worst gap, so one GPS jump or a different crossing point of
    the area border makes trips on the same road look far apart. The average gap follows what a
    person sees: whether two lines run along the same streets. Every trip goes from A to B, so a
    point is only compared with the other route's segments near the same share of the way,
    which keeps this fast without missing the nearest stretch.
    """
    return (_one_way_gap(first, second, window) + _one_way_gap(second, first, window)) / 2


def _one_way_gap(points: Samples, route: Samples, window: int) -> float:
    last = len(route) - 2  # Index of the route's last segment.
    scale = last / max(len(points) - 1, 1)
    total = 0.0
    for index, (px, py) in enumerate(points):
        centre = round(index * scale)
        best = math.inf
        for segment in range(max(centre - window, 0), min(centre + window, last) + 1):
            (ax, ay), (bx, by) = route[segment], route[segment + 1]
            dx, dy = bx - ax, by - ay
            length_squared = dx * dx + dy * dy
            t = ((px - ax) * dx + (py - ay) * dy) / length_squared if length_squared else 0.0
            t = min(max(t, 0.0), 1.0)
            best = min(best, math.hypot(px - ax - t * dx, py - ay - t * dy))
        total += best
    return total / len(points)


def _centrality(samples: dict[int, Samples]) -> dict[int, float]:
    """Each trip's mean average gap to every other trip shown: lower is more central."""
    # Coarser samples are enough to rank trips and keep 150-trip clusters quick.
    coarse = {
        member: points[:: SAMPLES_PER_ROUTE // CENTRALITY_SAMPLES] for member, points in samples.items()
    }
    totals = dict.fromkeys(samples, 0.0)
    for first, second in combinations(coarse, 2):
        gap = average_gap(coarse[first], coarse[second], window=3)
        totals[first] += gap
        totals[second] += gap
    others = max(len(samples) - 1, 1)
    return {member: total / others for member, total in totals.items()}


def choose_candidates(
    members: list[int], lines: list[Polyline], limits: TaskLimits
) -> tuple[int, list[dict[str, Any]]]:
    """Pick the representative and the most central routes that are clearly apart from it.

    `members` is in popularity order, so its first entry is the algorithm's representative.
    Returns the most central member and the candidates, representative first.
    """
    samples = {member: resample(lines[member]) for member in members}
    centrality = _centrality(samples)
    ranked = sorted(members, key=lambda member: (centrality[member], members.index(member)))
    central, representative = ranked[0], members[0]

    # Alternatives are tried from the most central trip outwards, so the representative competes
    # with the strongest distinct routes rather than with outliers that are easy to rule out.
    others = [member for member in ranked if member != representative]
    chosen = [(representative, "algorithm")]
    for member in others:
        if len(chosen) >= limits.candidates:
            break
        if not any(routes_match(lines[member], lines[kept], limits.separation_m) for kept, _ in chosen):
            chosen.append((member, "central" if member == central else "other"))

    scale = max(len(members) - 1, 1)
    candidates = [
        {
            "member": member,
            "role": role,
            "average_gap_to_representative_m": round(
                average_gap(samples[member], samples[representative]), 1
            ),
            "frechet_to_representative_m": round(frechet_distance(lines[member], lines[representative]), 1),
            # 0 is the most central trip shown, 1 the least central.
            "centrality_rank": round(ranked.index(member) / scale, 3),
            "popularity_rank": members.index(member) + 1,
        }
        for member, role in chosen
    ]
    return central, candidates


def _member_positions(route: Route, positions: dict[tuple, list[int]]) -> list[int]:
    """Search positions of a route's members, in the order the service returned them."""
    taken: dict[tuple, int] = defaultdict(int)
    members = []
    for member in route.members:
        key = (member.trajectory_id, member.exit_a_time, member.entry_b_time)
        candidates = positions.get(key, [])
        if taken[key] >= len(candidates):
            raise ValueError(f"The clustering returned a member that is not in the search: {key}")
        members.append(candidates[taken[key]])
        taken[key] += 1
    return members


def find_representative(route: Route, members: list[int], subtrajectories: list[Subtrajectory]) -> int:
    """The cluster member whose own points are the representative route the service returned.

    The service returns the representative only as points, so this checks which trip they belong
    to instead of assuming one. If none matches, the study stops rather than guessing.
    """
    matches = [member for member in members if _same_route(route, subtrajectories[member])]
    if not matches:
        raise ValueError(
            "The clustering returned a representative route that matches none of its cluster's trips"
        )
    # Identical trips are interchangeable; prefer the one the service lists first.
    return matches[0]


def _same_route(route: Route, subtrajectory: Subtrajectory) -> bool:
    return len(route.points) == len(subtrajectory.points) and all(
        abs(returned.latitude - own.latitude) <= SAME_POINT_DEGREES
        and abs(returned.longitude - own.longitude) <= SAME_POINT_DEGREES
        for returned, own in zip(route.points, subtrajectory.points, strict=True)
    )


def build_search(
    search_id: str,
    label: str,
    query: dict[str, Any],
    subtrajectories: list[Subtrajectory],
    epsilons: list[float],
    limits: TaskLimits,
) -> dict[str, Any]:
    """Cluster one search at every epsilon and turn the chosen clusters into tasks."""
    if not subtrajectories:
        raise ValueError("The search found no subtrajectories between A and B")
    if not epsilons or any(not math.isfinite(epsilon) or epsilon <= 0 for epsilon in epsilons):
        raise ValueError("Epsilons must be positive numbers")
    if limits.candidates < 2 or not limits.separation_m >= 0:
        raise ValueError("A task needs at least two candidates and a non-negative separation")

    lines = [entry.polyline for entry in build_polylines(projection(subtrajectories)[0])]
    # The service identifies members by trajectory and crossing times; map them to search positions.
    positions: dict[tuple, list[int]] = defaultdict(list)
    for index, item in enumerate(subtrajectories):
        positions[(item.trajectory_id, item.exit_a_time, item.entry_b_time)].append(index)

    tasks, skipped = [], []
    for epsilon in sorted(set(epsilons)):
        routes = ClusteringService().find_routes(subtrajectories, epsilon) or []
        cluster_sizes = sorted((len(route.members) for route in routes), reverse=True)
        eligible = [
            (cluster_index, route)
            for cluster_index, route in enumerate(routes)
            if len(route.members) >= limits.min_size
        ]
        eligible.sort(key=lambda item: (-len(item[1].members), item[0]))
        for cluster_index, route in eligible[: limits.max_clusters]:
            task_id = f"{search_id}-e{epsilon:g}-c{cluster_index}"
            members = _member_positions(route, positions)
            representative = find_representative(route, members, subtrajectories)
            # Representative first, the rest in the service's (popularity) order.
            members = [representative] + [member for member in members if member != representative]
            cluster_size = len(members)
            if cluster_size > limits.max_shown:
                # The seed makes a re-run of the same search give the same sample.
                kept = Random(task_id).sample(range(1, cluster_size), limits.max_shown - 1)
                members = [members[0]] + [members[index] for index in sorted(kept)]
            central, candidates = choose_candidates(members, lines, limits)
            if len(candidates) < 2:
                skipped.append({"id": task_id, "epsilon_m": epsilon, "cluster_size": cluster_size})
                continue
            tasks.append(
                {
                    "id": task_id,
                    "search": search_id,
                    "epsilon_m": epsilon,
                    "cluster_index": cluster_index,
                    "cluster_count": len(routes),
                    "all_cluster_sizes": cluster_sizes,
                    "cluster_size": cluster_size,
                    "members": members,
                    "representative": members[0],
                    "representative_source": "ClusteringService.find_routes",
                    "central": central,
                    "candidates": candidates,
                }
            )

    # Export only the trips some task shows, renumbered in search order.
    used = sorted({member for task in tasks for member in task["members"]})
    renumber = {old: new for new, old in enumerate(used)}
    for task in tasks:
        task["members"] = [renumber[member] for member in task["members"]]
        task["representative"] = renumber[task["representative"]]
        task["central"] = renumber[task["central"]]
        for candidate in task["candidates"]:
            candidate["member"] = renumber[candidate["member"]]

    return {
        "id": search_id,
        "label": label,
        "query": query,
        "settings": {"candidates": limits.candidates, "separation_m": limits.separation_m},
        "subtrajectory_count": len(subtrajectories),
        "skipped_tasks": skipped,
        "subtrajectories": [
            {
                "trajectory_id": item.trajectory_id,
                "exit_a_time": item.exit_a_time.isoformat(),
                "entry_b_time": item.entry_b_time.isoformat(),
                "points": [
                    [round(point.latitude, COORDINATE_DECIMALS), round(point.longitude, COORDINATE_DECIMALS)]
                    for point in item.points
                ],
            }
            for item in (subtrajectories[index] for index in used)
        ],
        "tasks": tasks,
    }


def build_study(
    title: str,
    searches: list[dict[str, Any]],
    reveal_after_each: bool,
    tasks_per_epsilon: dict[float, int] | None = None,
) -> dict[str, Any]:
    """Combine searches into one study file that is sent to every participant.

    Tasks marked `excluded` in the coordinator are left out. tasks_per_epsilon then caps how many
    tasks each epsilon contributes across all searches; an epsilon it does not mention keeps all its tasks.
    """
    searches = [
        {**search, "tasks": [task for task in search["tasks"] if not task.get("excluded")]}
        for search in searches
    ]
    if tasks_per_epsilon:
        searches = limit_tasks(searches, tasks_per_epsilon)
    searches = [search for search in searches if search["tasks"]]
    if not searches:
        raise ValueError("The study needs at least one search with at least one task")
    now = datetime.now(UTC)
    return {
        "format": STUDY_FORMAT,
        "id": f"study-{now:%Y%m%d-%H%M%S}",
        "title": title,
        "created": now.isoformat(timespec="seconds"),
        "reveal_after_each": reveal_after_each,
        "tasks_per_epsilon": {f"{epsilon:g}": count for epsilon, count in (tasks_per_epsilon or {}).items()},
        "searches": searches,
    }


def limit_tasks(searches: list[dict[str, Any]], tasks_per_epsilon: dict[float, int]) -> list[dict[str, Any]]:
    """Keep at most the given number of tasks per epsilon, taken in turn from each search.

    Each search's tasks for one epsilon are largest cluster first, so taking them in turn keeps
    the largest clusters while every search (every A-to-B pair) stays represented.
    """
    if any(count < 0 for count in tasks_per_epsilon.values()):
        raise ValueError("The number of tasks per epsilon cannot be negative")
    limits = {float(epsilon): count for epsilon, count in tasks_per_epsilon.items()}
    kept: set[str] = set()
    for epsilon in {task["epsilon_m"] for search in searches for task in search["tasks"]}:
        queues = [
            [task["id"] for task in search["tasks"] if task["epsilon_m"] == epsilon] for search in searches
        ]
        limit = limits.get(float(epsilon), sum(len(queue) for queue in queues))
        chosen: list[str] = []
        for depth in range(max((len(queue) for queue in queues), default=0)):
            chosen.extend(queue[depth] for queue in queues if depth < len(queue))
        kept.update(chosen[:limit])
    return [
        {**search, "tasks": [task for task in search["tasks"] if task["id"] in kept]} for search in searches
    ]


def chance_tail(probabilities: list[float], observed: int) -> float | None:
    """P(at least `observed` successes) when each trial succeeds with its own probability.

    This is the one-sided test of "picked it more often than guessing would": with k candidates
    a guess picks any one of them with probability 1/k, and k can differ between tasks.
    """
    if not probabilities:
        return None
    distribution = [1.0]  # distribution[i] = P(exactly i successes so far)
    for probability in probabilities:
        distribution = [
            (distribution[i] if i < len(distribution) else 0.0) * (1 - probability)
            + (distribution[i - 1] * probability if i > 0 else 0.0)
            for i in range(len(distribution) + 1)
        ]
    return min(1.0, sum(distribution[observed:]))


def analyse(study: dict[str, Any], answer_files: list[dict[str, Any]]) -> dict[str, Any]:
    """Analyse acceptance answers, or pick answers from pages exported before acceptance."""
    if study.get("format") != STUDY_FORMAT:
        raise ValueError("Expected a candidate study file; export the study again from this version")
    formats = {answers.get("format") for answers in answer_files}
    if formats == {ANSWERS_FORMAT}:
        return _analyse_acceptance(study, answer_files)
    if formats == {PICK_ANSWERS_FORMAT}:
        return _analyse_picks(study, answer_files)
    if formats <= {ANSWERS_FORMAT, PICK_ANSWERS_FORMAT}:
        raise ValueError(
            "Some answers pick one route and some tick acceptable routes; analyse each kind separately"
        )
    raise ValueError("Expected participant answers files from a candidate study")


def _read_answers(
    study: dict[str, Any], answer_files: list[dict[str, Any]], tasks: dict[str, Any]
) -> tuple[list[str], dict[str, dict[str, dict[str, Any]]]]:
    """Participants in file order and each task's answer per participant, after checking the files."""
    participants: list[str] = []
    by_task: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for answers in answer_files:
        if answers.get("study") != study["id"]:
            raise ValueError(
                f"{answers.get('participant')!r} answered another study ({answers.get('study')})"
            )
        name = answers["participant"]
        if name in participants:
            raise ValueError(f"Two answer files are from participant {name!r}")
        participants.append(name)
        for answer in answers["answers"]:
            if answer["task"] in tasks:
                by_task[answer["task"]][name] = answer
    return participants, by_task


def _analyse_picks(study: dict[str, Any], answer_files: list[dict[str, Any]]) -> dict[str, Any]:
    """Count how often people pick the algorithm's route, the central route, and the same route.

    Each is compared with guessing: with k candidates a guess hits a given one 1/k of the time,
    and two guessing people pick the same candidate 1/k of the time.
    """
    tasks = {task["id"]: (search, task) for search in study["searches"] for task in search["tasks"]}
    participants, by_task = _read_answers(study, answer_files, tasks)
    picks = {
        task: {name: answer["picked"] for name, answer in answers.items()}
        for task, answers in by_task.items()
    }
    seconds = {
        task: [answer.get("seconds", 0) for answer in answers.values()] for task, answers in by_task.items()
    }

    rows = []
    for task_id, (search, task) in tasks.items():
        candidates = {candidate["member"]: candidate for candidate in task["candidates"]}
        task_picks = picks.get(task_id, {})
        if set(task_picks.values()) - set(candidates):
            raise ValueError(f"Task {task_id} has a pick that is not one of its candidates")
        same = [first == second for first, second in combinations(task_picks.values(), 2)]
        roles = Counter(candidates[picked]["role"] for picked in task_picks.values())
        rows.append(
            {
                "task": task_id,
                "search": search["label"] or search["id"],
                "epsilon_m": task["epsilon_m"],
                "cluster_size": task["cluster_size"],
                "candidates": len(candidates),
                "has_central": any(candidate["role"] == "central" for candidate in task["candidates"]),
                "answers": len(task_picks),
                "picks": [{"participant": name, **candidates[picked]} for name, picked in task_picks.items()],
                "algorithm": roles["algorithm"],
                "central": roles["central"],
                "other": roles["other"],
                "pairs": len(same),
                "same_pairs": sum(same),
                "median_seconds": statistics.median(seconds[task_id]) if seconds.get(task_id) else None,
            }
        )

    groups = {"all": rows}
    for epsilon in sorted({row["epsilon_m"] for row in rows}):
        groups[f"epsilon {epsilon:g} m"] = [row for row in rows if row["epsilon_m"] == epsilon]
    return {
        "kind": "picks",
        "study": study["id"],
        "participants": participants,
        "summary": {name: _summarise(group) for name, group in groups.items()},
        "tasks": rows,
    }


def _summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Pool every pick in the group and compare each count with what guessing would give."""
    answered = [row for row in rows if row["answers"]]
    with_central = [row for row in answered if row["has_central"]]

    def guesses(group: list[dict[str, Any]], count: str) -> list[float]:
        return [1 / row["candidates"] for row in group for _ in range(row[count])]

    def compare(hits: int, trials: list[float]) -> dict[str, float | None]:
        return {
            "share": hits / len(trials) if trials else None,
            "chance": statistics.fmean(trials) if trials else None,
            "p": chance_tail(trials, hits),
        }

    return {
        "tasks": len(rows),
        "answered_tasks": len(answered),
        "picks": sum(row["answers"] for row in answered),
        "algorithm": compare(sum(row["algorithm"] for row in answered), guesses(answered, "answers")),
        "central_tasks": len(with_central),
        "central": compare(sum(row["central"] for row in with_central), guesses(with_central, "answers")),
        "pairs": sum(row["pairs"] for row in answered),
        # Pairs in one task share picks, so they are not independent: read this p-value loosely.
        "humans": compare(sum(row["same_pairs"] for row in answered), guesses(answered, "pairs")),
    }


def _analyse_acceptance(study: dict[str, Any], answer_files: list[dict[str, Any]]) -> dict[str, Any]:
    """How often each kind of route is accepted, and whether the algorithm's route does worse.

    Every participant judges every candidate, so each (participant, candidate) is one judgement.
    """
    tasks = {task["id"]: (search, task) for search in study["searches"] for task in search["tasks"]}
    participants, by_task = _read_answers(study, answer_files, tasks)

    rows = []
    for task_id, (search, task) in tasks.items():
        candidates = {candidate["member"]: candidate for candidate in task["candidates"]}
        answers = by_task.get(task_id, {})
        judgements = []  # One per participant and candidate.
        best = []
        for name, answer in answers.items():
            accepted = set(answer["accepted"])
            if accepted - set(candidates) or (
                answer.get("best") is not None and answer["best"] not in accepted
            ):
                raise ValueError(
                    f"Task {task_id}: {name!r} accepted or preferred a route that is not a candidate"
                )
            for member, candidate in candidates.items():
                judgements.append(
                    {
                        "participant": name,
                        **candidate,
                        "accepted": member in accepted,
                        "best": member == answer.get("best"),
                    }
                )
            if answer.get("best") is not None:
                best.append(candidates[answer["best"]]["role"])
        decisions = {(j["participant"], j["member"]): j["accepted"] for j in judgements}
        agree = [
            decisions[first, member] == decisions[second, member]
            for first, second in combinations(answers, 2)
            for member in candidates
        ]
        rows.append(
            {
                "task": task_id,
                "search": search["label"] or search["id"],
                "epsilon_m": task["epsilon_m"],
                "cluster_size": task["cluster_size"],
                "candidates": len(candidates),
                "has_central": any(candidate["role"] == "central" for candidate in task["candidates"]),
                "answers": len(answers),
                "judgements": judgements,
                "accepted": {
                    role: sum(j["accepted"] for j in judgements if j["role"] == role)
                    for role in ("algorithm", "central", "other")
                },
                "judged": Counter(j["role"] for j in judgements),
                "all_accepted": sum(len(a["accepted"]) == len(candidates) for a in answers.values()),
                "none_accepted": sum(not a["accepted"] for a in answers.values()),
                "best": Counter(best),
                "agreements": sum(agree),
                "comparisons": len(agree),
                "median_seconds": statistics.median(a.get("seconds", 0) for a in answers.values())
                if answers
                else None,
            }
        )

    groups = {"all": rows}
    for epsilon in sorted({row["epsilon_m"] for row in rows}):
        groups[f"epsilon {epsilon:g} m"] = [row for row in rows if row["epsilon_m"] == epsilon]
    return {
        "kind": "acceptance",
        "study": study["id"],
        "participants": participants,
        "summary": {name: _summarise_acceptance(group) for name, group in groups.items()},
        "tasks": rows,
    }


def sign_test(wins: int, losses: int) -> float | None:
    """Two-sided p-value that wins and losses are equally likely (ties are left out)."""
    if wins + losses == 0:
        return None
    return min(1.0, 2 * chance_tail([0.5] * (wins + losses), max(wins, losses)))


def _summarise_acceptance(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Pool every judgement in the group.

    The algorithm-versus-central comparison pairs the two judgements one participant made in one
    task: only the cases where exactly one of the two routes was accepted say which is better.
    """
    answered = [row for row in rows if row["answers"]]

    def rate(role: str) -> dict[str, float | int | None]:
        judged = sum(row["judged"][role] for row in answered)
        accepted = sum(row["accepted"][role] for row in answered)
        return {"accepted": accepted, "judged": judged, "share": accepted / judged if judged else None}

    only_algorithm = only_central = 0
    for row in answered:
        if not row["has_central"]:
            continue
        by_person: dict[str, dict[str, bool]] = defaultdict(dict)
        for judgement in row["judgements"]:
            if judgement["role"] in ("algorithm", "central"):
                by_person[judgement["participant"]][judgement["role"]] = judgement["accepted"]
        for decided in by_person.values():
            only_algorithm += decided["algorithm"] and not decided["central"]
            only_central += decided["central"] and not decided["algorithm"]

    answers = sum(row["answers"] for row in answered)
    best = sum((row["best"] for row in answered), Counter())
    comparisons = sum(row["comparisons"] for row in answered)
    return {
        "tasks": len(rows),
        "answered_tasks": len(answered),
        "answers": answers,
        "algorithm": rate("algorithm"),
        "central": rate("central"),
        "other": rate("other"),
        "versus_central": {
            "only_algorithm": only_algorithm,
            "only_central": only_central,
            "p": sign_test(only_algorithm, only_central),
        },
        "all_accepted": sum(row["all_accepted"] for row in answered) / answers if answers else None,
        "none_accepted": sum(row["none_accepted"] for row in answered) / answers if answers else None,
        "best": {role: best[role] for role in ("algorithm", "central", "other")},
        "best_given": sum(best.values()),
        "agreement": sum(row["agreements"] for row in answered) / comparisons if comparisons else None,
    }
