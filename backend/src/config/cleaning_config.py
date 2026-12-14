from dataclasses import dataclass


@dataclass(frozen=True)
class CleaningConfig:
    bbox: tuple[float, float, float, float]  # (lat_min, lat_max, lon_min, lon_max)
    max_speed: float  # m/s
    max_accel: float  # m/s²
    max_identical_coords: int  # Longest run of identical coordinates kept as is
    gap_time: float  # seconds
    gap_distance: float  # metres
    min_points: int  # Minimum points a trajectory must keep


PORTO = CleaningConfig(
    bbox=(40.9, 41.4, -8.8, -8.4),
    max_speed=50.0,
    max_accel=10.0,
    max_identical_coords=4,
    gap_time=60.0,
    gap_distance=500.0,
    min_points=2,
)

BEIJING = CleaningConfig(
    bbox=(39.4, 41.1, 115.4, 117.5),
    max_speed=50.0,
    max_accel=10.0,
    max_identical_coords=4,
    gap_time=900.0,
    gap_distance=10000.0,
    min_points=2,
)

_CONFIGS = {
    "Porto": PORTO,
    "Beijing": BEIJING,
}


def get_config(city: str) -> CleaningConfig:
    """Returns configuration for input city"""
    try:
        return _CONFIGS[city]
    except KeyError:
        raise KeyError(f"Clean config missing {city}") from None
