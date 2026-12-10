from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from helpers.trajectory_helpers import convert_beijing_trajectory, convert_porto_trajectory
from models.beijing_trajectory import BeijingTrajectory, TrajectoryPoint
from models.porto_trajectory import PortoTrajectory
from models.uniformed_trajectories import VehicleType


def test_convert_porto_trajectory():
    """Convert a Porto trip, giving its points timestamps 15 seconds apart."""
    start = datetime(2013, 7, 1, 8, 0, 0, tzinfo=UTC)
    porto = PortoTrajectory(
        trip_id=1,
        taxi_id=20000589,
        timestamp=int(start.timestamp()),
        missing_data=False,
        polyline=[[-8.61, 41.14], [-8.62, 41.15], [-8.63, 41.16]],
    )

    result = convert_porto_trajectory(porto)

    assert result.vehicle_id == "20000589"
    assert result.vehicle_type == VehicleType.TAXI
    assert result.city == "Porto"
    positions = [(p.longitude, p.latitude) for p in result.points]
    assert positions == [(-8.61, 41.14), (-8.62, 41.15), (-8.63, 41.16)]
    assert [p.point_timestamp for p in result.points] == [
        start,
        start + timedelta(seconds=15),
        start + timedelta(seconds=30),
    ]


def test_convert_beijing_trajectory():
    """Convert a Beijing trajectory, reading its timestamps as Beijing local time."""
    beijing = BeijingTrajectory(
        taxi_id=366,
        points=[
            TrajectoryPoint(date_time="2008-02-02 15:36:08", longitude="116.51172", latitude="39.92123"),
            TrajectoryPoint(date_time="2008-02-02 15:46:08", longitude="116.51135", latitude="39.93883"),
        ],
    )

    result = convert_beijing_trajectory(beijing)

    beijing_time = ZoneInfo("Asia/Shanghai")
    assert result.vehicle_id == "366"
    assert result.vehicle_type == VehicleType.TAXI
    assert result.city == "Beijing"
    positions = [(p.longitude, p.latitude) for p in result.points]
    assert positions == [(116.51172, 39.92123), (116.51135, 39.93883)]
    assert [p.point_timestamp for p in result.points] == [
        datetime(2008, 2, 2, 15, 36, 8, tzinfo=beijing_time),
        datetime(2008, 2, 2, 15, 46, 8, tzinfo=beijing_time),
    ]
    assert result.points[0].point_timestamp == datetime(2008, 2, 2, 7, 36, 8, tzinfo=UTC)
