from dataclasses import dataclass


@dataclass
class PortoTrajectory:
    trip_id: int
    taxi_id: int
    timestamp: int
    missing_data: bool
    polyline: list[list[float]]
