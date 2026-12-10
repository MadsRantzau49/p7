from datetime import UTC, datetime, timedelta
from itertools import combinations

import pytest
from models.similarity import GPSCoordinate, Polyline, ProjectedPoint, Route
from models.subtrajectory import Subtrajectory
from models.uniformed_trajectories import UniformedTrajectoryPoint
from services.clustering_service import ClusteringService
from trajectory_builder.representative_study.study import (
    ANSWERS_FORMAT,
    PICK_ANSWERS_FORMAT,
    TaskLimits,
    analyse,
    average_gap,
    build_search,
    build_study,
    chance_tail,
    frechet_distance,
    resample,
)

MOMENT = datetime(2020, 1, 1, tzinfo=UTC)
METRE_LATITUDE = 1 / 111_320  # Degrees of latitude per metre, near enough for these tests.
BASE_LATITUDE = 41.15


def _line(*coordinates: tuple[float, float]) -> Polyline:
    return Polyline.from_points([ProjectedPoint(x, y) for x, y in coordinates])


def _trip(trajectory_id: int, offset_m: float) -> Subtrajectory:
    """A 1 km eastward trip shifted offset_m metres north."""
    moment = MOMENT + timedelta(minutes=trajectory_id)
    points = [
        UniformedTrajectoryPoint(-8.61 + step * 0.0012, moment, BASE_LATITUDE + offset_m * METRE_LATITUDE)
        for step in range(11)
    ]
    return Subtrajectory(trajectory_id, trajectory_id, moment, moment + timedelta(minutes=5), points)


def _search(offsets: list[float], epsilons=(100,), limits=None):
    trips = [_trip(number, offset) for number, offset in enumerate(offsets, start=1)]
    query = {"area_a": [-8.62, 41.14, -8.611, 41.16], "area_b": [-8.598, 41.14, -8.59, 41.16]}
    return build_search("s1", "Test", query, trips, list(epsilons), limits or TaskLimits(min_size=2))


def _offset(search, member: int) -> float:
    """Read back a trip's northward offset in metres from its exported points."""
    return (search["subtrajectories"][member]["points"][0][0] - BASE_LATITUDE) / METRE_LATITUDE


def test_frechet_distance_of_parallel_lines_is_their_gap():
    """Two parallel lines 12 m apart are 12 m apart in Fréchet distance."""
    distance = frechet_distance(_line((0, 0), (100, 0)), _line((0, 12), (100, 12)))
    assert distance == pytest.approx(12, abs=0.1)


def test_average_gap_is_not_dominated_by_one_bad_point():
    """A single 60 m GPS jump sets the Fréchet distance but barely moves the average gap."""
    straight = _line(*[(x, 0) for x in range(0, 1001, 50)])
    jump = _line(*[(x, 60 if x == 500 else 0) for x in range(0, 1001, 50)])
    assert frechet_distance(straight, jump) == pytest.approx(60, abs=0.1)
    assert average_gap(resample(straight), resample(jump)) < 5


def test_candidates_are_apart_and_include_the_representative_and_central_trip():
    """The representative comes first, the central trip is offered, and all candidates are 20 m apart."""
    search = _search([-60, -45, -30, -15, 0, 15, 30, 45, 60, 1, -1])
    (task,) = search["tasks"]
    candidates = task["candidates"]
    assert candidates[0] == {**candidates[0], "member": task["representative"], "role": "algorithm"}
    assert 2 <= len(candidates) <= 4
    offsets = [_offset(search, candidate["member"]) for candidate in candidates]
    assert all(abs(first - second) >= 20 - 0.5 for first, second in combinations(offsets, 2))
    assert abs(_offset(search, task["central"])) <= 1.5
    if abs(_offset(search, task["representative"]) - _offset(search, task["central"])) >= 20:
        assert [c["member"] for c in candidates if c["role"] == "central"] == [task["central"]]


def test_representative_is_the_route_the_clustering_service_returns():
    """Each task's algorithm route is exactly the representative ClusteringService.find_routes gives."""
    offsets = [-60, -45, -30, -15, 0, 15, 30, 45, 60, 1, -1, 300, 305, 290]
    search = _search(offsets, epsilons=(50, 100))
    trips = [_trip(number, offset) for number, offset in enumerate(offsets, start=1)]
    assert search["tasks"]
    for task in search["tasks"]:
        route = ClusteringService().find_routes(trips, task["epsilon_m"])[task["cluster_index"]]
        exported = search["subtrajectories"][task["representative"]]
        assert exported["points"] == [[round(p.latitude, 6), round(p.longitude, 6)] for p in route.points]
        assert exported["trajectory_id"] == route.members[0].trajectory_id
        assert task["cluster_size"] == len(route.members)
        assert task["representative_source"] == "ClusteringService.find_routes"


def test_a_representative_matching_no_trip_stops_the_search(monkeypatch):
    """If the service's representative cannot be found among its cluster's trips, nothing is guessed."""
    original = ClusteringService.find_routes

    def shifted(self, subtrajectories, epsilon):
        routes = original(self, subtrajectories, epsilon)
        return [
            Route(
                [GPSCoordinate(p.latitude + 0.001, p.longitude) for p in route.points],
                route.count,
                route.members,
            )
            for route in routes
        ]

    monkeypatch.setattr(ClusteringService, "find_routes", shifted)
    with pytest.raises(ValueError, match="matches none of its cluster's trips"):
        _search([-60, -30, 0, 30, 60])


def test_a_cluster_without_distinct_routes_is_skipped():
    """When every trip runs within the minimum gap of the representative there is nothing to choose."""
    search = _search([0, 1, 2, 3])
    assert search["tasks"] == []
    assert len(search["skipped_tasks"]) == 1


def test_large_clusters_show_a_sample_that_keeps_the_representative():
    """A cluster above the display limit is sampled, keeps its size, and exports only shown trips."""
    offsets = [index * 7.0 for index in range(12)]
    limits = TaskLimits(min_size=2, max_shown=5)
    search = _search(offsets, limits=limits)
    (task,) = search["tasks"]
    assert task["cluster_size"] == 12
    assert len(task["members"]) == 5
    assert task["representative"] == task["members"][0]
    assert search["subtrajectory_count"] == 12
    assert len(search["subtrajectories"]) == 5
    assert search == _search(offsets, limits=limits)


def test_chance_tail_matches_a_fair_coin():
    """Three tosses of a fair coin all land heads one time in eight."""
    assert chance_tail([0.5] * 3, 3) == pytest.approx(0.125)
    assert chance_tail([0.5] * 3, 0) == pytest.approx(1)


def _answers(study, participant, picks):
    return {
        "format": PICK_ANSWERS_FORMAT,
        "study": study["id"],
        "participant": participant,
        "answers": [{"task": task, "picked": picked, "seconds": 4} for task, picked in picks.items()],
    }


def test_analysis_counts_algorithm_central_and_matching_picks_against_guessing():
    """Two of three people pick the algorithm's route; they are also the one matching pair."""
    study = build_study("Test", [_search([-60, -30, 0, 30, 60, 1, -1])], reveal_after_each=True)
    (task,) = study["searches"][0]["tasks"]
    representative = task["representative"]
    other = next(c["member"] for c in task["candidates"] if c["member"] != representative)

    result = analyse(
        study,
        [
            _answers(study, "ann", {task["id"]: representative}),
            _answers(study, "bo", {task["id"]: representative}),
            _answers(study, "cy", {task["id"]: other}),
        ],
    )
    summary = result["summary"]["all"]
    guess = 1 / len(task["candidates"])
    assert summary["picks"] == 3
    assert summary["algorithm"]["share"] == pytest.approx(2 / 3)
    assert summary["algorithm"]["chance"] == pytest.approx(guess)
    assert summary["algorithm"]["p"] == pytest.approx(chance_tail([guess] * 3, 2))
    assert summary["humans"]["share"] == pytest.approx(1 / 3)
    assert {pick["participant"]: pick["role"] for pick in result["tasks"][0]["picks"]}["ann"] == "algorithm"


def test_analysis_rejects_answers_from_another_study():
    """Mixing up study files must not silently produce numbers."""
    study = build_study("Test", [_search([-30, 0, 30])], reveal_after_each=False)
    answers = _answers(study, "ann", {})
    answers["study"] = "another"
    with pytest.raises(ValueError, match="another study"):
        analyse(study, [answers])


def _accepts(study, participant, judgements):
    """judgements: task -> (accepted members, best member or None)."""
    return {
        "format": ANSWERS_FORMAT,
        "study": study["id"],
        "participant": participant,
        "answers": [
            {"task": task, "accepted": sorted(accepted), "best": best, "seconds": 4}
            for task, (accepted, best) in judgements.items()
        ],
    }


def test_acceptance_analysis_counts_accepted_routes_per_role():
    """Ann accepts everything, Bo only the central route, Cy nothing."""
    # The representative (40 m off) is not the central trip, so both are candidates.
    study = build_study("Test", [_search([60, 40, -60, -30, 0, 30, 1, -1])], reveal_after_each=False)
    (task,) = study["searches"][0]["tasks"]
    members = {c["member"] for c in task["candidates"]}
    central = next(c["member"] for c in task["candidates"] if c["role"] == "central")
    k = len(members)

    result = analyse(
        study,
        [
            _accepts(study, "ann", {task["id"]: (members, task["representative"])}),
            _accepts(study, "bo", {task["id"]: ({central}, None)}),
            _accepts(study, "cy", {task["id"]: (set(), None)}),
        ],
    )
    summary = result["summary"]["all"]
    assert result["kind"] == "acceptance"
    assert summary["algorithm"] == {"accepted": 1, "judged": 3, "share": pytest.approx(1 / 3)}
    assert summary["central"]["share"] == pytest.approx(2 / 3)
    assert summary["versus_central"]["only_algorithm"] == 0
    assert summary["versus_central"]["only_central"] == 1
    assert summary["all_accepted"] == pytest.approx(1 / 3)
    assert summary["none_accepted"] == pytest.approx(1 / 3)
    assert summary["best"]["algorithm"] == 1
    # Ann and Bo agree on the central route only, Ann and Cy on nothing, Bo and Cy on the rest.
    assert summary["agreement"] == pytest.approx(k / (3 * k))
    assert len(result["tasks"][0]["judgements"]) == 3 * k


def test_acceptance_and_pick_answers_are_not_mixed():
    """The two kinds of answer measure different things, so one analysis must not pool them."""
    study = build_study("Test", [_search([-60, -30, 0, 30, 60])], reveal_after_each=False)
    (task,) = study["searches"][0]["tasks"]
    with pytest.raises(ValueError, match="analyse each kind separately"):
        analyse(
            study,
            [
                _answers(study, "ann", {task["id"]: task["representative"]}),
                _accepts(study, "bo", {task["id"]: ({task["representative"]}, None)}),
            ],
        )


def test_a_best_route_must_be_one_the_participant_accepted():
    """A best route the participant did not accept means the answers file is broken."""
    study = build_study("Test", [_search([-60, -30, 0, 30, 60])], reveal_after_each=False)
    (task,) = study["searches"][0]["tasks"]
    with pytest.raises(ValueError, match="not a candidate"):
        analyse(study, [_accepts(study, "ann", {task["id"]: (set(), task["representative"])})])


def _fake_search(search_id, sizes_by_epsilon):
    tasks = [
        {"id": f"{search_id}-e{epsilon}-c{index}", "epsilon_m": epsilon, "cluster_size": size}
        for epsilon, sizes in sizes_by_epsilon.items()
        for index, size in enumerate(sizes)
    ]
    return {"id": search_id, "label": search_id, "tasks": tasks}


def test_tasks_per_epsilon_takes_the_largest_clusters_in_turn_from_each_search():
    """A limit keeps each search represented; an epsilon without a limit keeps every task."""
    first = _fake_search("s1", {100: [50, 40, 30], 500: [90, 80]})
    second = _fake_search("s2", {100: [20, 10], 500: [70]})
    study = build_study("Test", [first, second], reveal_after_each=False, tasks_per_epsilon={100: 3})
    kept = [task["id"] for search in study["searches"] for task in search["tasks"]]
    assert kept == ["s1-e100-c0", "s1-e100-c1", "s1-e500-c0", "s1-e500-c1", "s2-e100-c0", "s2-e500-c0"]
    assert study["tasks_per_epsilon"] == {"100": 3}
    # The searches passed in are left as they were.
    assert len(first["tasks"]) == 5


def test_a_search_left_without_tasks_is_dropped_from_the_study():
    """Limiting an epsilon to zero removes a search that only had tasks there."""
    only_small = _fake_search("s1", {100: [50]})
    other = _fake_search("s2", {500: [70]})
    study = build_study("Test", [only_small, other], reveal_after_each=False, tasks_per_epsilon={100: 0})
    assert [search["id"] for search in study["searches"]] == ["s2"]


def test_excluded_tasks_are_left_out_before_the_limit():
    """An unticked task never reaches the study, and the limit counts only the ticked ones."""
    search = _fake_search("s1", {500: [90, 80, 70]})
    search["tasks"][0]["excluded"] = True
    study = build_study("Test", [search], reveal_after_each=False, tasks_per_epsilon={500: 1})
    assert [task["id"] for task in study["searches"][0]["tasks"]] == ["s1-e500-c1"]
