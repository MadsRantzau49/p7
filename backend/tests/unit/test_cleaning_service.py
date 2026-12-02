from datetime import datetime, timedelta

from config.cleaning_config import PORTO
from models.uniformed_trajectories import UniformedTrajectories, UniformedTrajectoryPoint, VehicleType
from services.cleaning_service import _clean_trajectory

BASE = datetime(2026, 1, 1, 8, 0, 0)

# Inside the Porto bbox. 0.001 deg of longitude here is ~84 m, so one step per
# 15 s is ~5.6 m/s at constant speed: well under the speed and accel limits.
LAT = 41.15
LON = -8.61


def _point(step: int, seconds: float) -> UniformedTrajectoryPoint:
    """Build a Porto point `step` longitude steps east, `seconds` after the base time."""
    return UniformedTrajectoryPoint(
        longitude=LON + step * 0.001,
        latitude=LAT,
        point_timestamp=BASE + timedelta(seconds=seconds),
    )


def _trajectory(points: list[UniformedTrajectoryPoint]) -> UniformedTrajectories:
    return UniformedTrajectories(
        vehicle_id="v1",
        vehicle_type=VehicleType.TAXI,
        trajectory_date=points[0].point_timestamp,
        points=points,
        trajectory_id=7,
        city="Porto",
    )


def test_gap_split_drops_a_single_point_segment():
    """A segment left with one point after a gap split is dropped; the rest is kept."""
    assert PORTO.min_points == 2
    main = [_point(0, 0), _point(1, 15), _point(2, 30)]
    lone = _point(3, 30 + PORTO.gap_time * 10)  # time gap isolates this point

    cleaned, report = _clean_trajectory(_trajectory([*main, lone]))

    assert report.gaps_found == 1
    assert len(cleaned) == 1
    assert cleaned[0].points == main
    assert lone not in cleaned[0].points
    assert report.segments_out == 1
    assert report.points_out == 3
    assert report.dropped is False


def test_gap_split_keeps_segments_with_two_or_more_points():
    """Segments with at least min_points points survive the gap split."""
    first = [_point(0, 0), _point(1, 15)]
    later = 15 + PORTO.gap_time * 10
    second = [_point(2, later), _point(3, later + 15), _point(4, later + 30)]

    cleaned, report = _clean_trajectory(_trajectory([*first, *second]))

    assert report.gaps_found == 1
    assert [c.points for c in cleaned] == [first, second]
    assert [c.trajectory_date for c in cleaned] == [first[0].point_timestamp, second[0].point_timestamp]
    assert all(c.trajectory_id is None for c in cleaned)
    assert report.segments_out == 2
    assert report.points_out == 5
    assert report.dropped is False
