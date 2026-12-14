import math

from models.similarity import GPSCoordinate, ProjectedPoint, ProjectedRoute, ProjectedSubtrajectory, Route
from models.subtrajectory import Subtrajectory
from pyproj import Proj
from pyproj.enums import TransformDirection


def centre_longitude(points) -> float:
    """Calculate the circular mean longitude in degrees."""
    x = sum(math.cos(math.radians(point.longitude)) for point in points)
    y = sum(math.sin(math.radians(point.longitude)) for point in points)
    return math.degrees(math.atan2(y, x))


def projection(
    subtrajectories: list[Subtrajectory],
) -> tuple[list[ProjectedSubtrajectory], Proj]:
    """Project GPS subtrajectories into a shared local coordinate system in metres."""
    if not subtrajectories:
        raise ValueError("Projection requires at least one subtrajectory.")

    # Collect all points so one projection can be used for every subtrajectory.
    points = []

    for subtrajectory in subtrajectories:
        if not subtrajectory.points:
            raise ValueError("Each subtrajectory must contain at least one point.")

        for point in subtrajectory.points:
            points.append(point)

    # Centre a custom Transverse Mercator projection on the input data.
    centre_lat = sum(point.latitude for point in points) / len(points)
    centre_lon = centre_longitude(points)

    transformer = Proj(
        proj="tmerc",
        lat_0=centre_lat,
        lon_0=centre_lon,
        ellps="WGS84",
        units="m",
    )

    projected_subtrajectories = []

    for subtrajectory in subtrajectories:
        # Transform a complete subtrajectory
        xs, ys = transformer.transform(
            [point.longitude for point in subtrajectory.points],
            [point.latitude for point in subtrajectory.points],
        )
        projected_points = [ProjectedPoint(x=x, y=y) for x, y in zip(xs, ys, strict=True)]

        projected_subtrajectories.append(
            ProjectedSubtrajectory(
                trajectory_id=subtrajectory.trajectory_id,
                exit_a_time=subtrajectory.exit_a_time,
                entry_b_time=subtrajectory.entry_b_time,
                projected_points=projected_points,
            )
        )

    return projected_subtrajectories, transformer


def inverse_projection(
    routes: list[ProjectedRoute],
    transformer: Proj,
) -> list[Route]:
    """Convert projected route points back to GPS coordinates in degrees."""
    if not routes:
        return []

    gps_routes = []
    for route in routes:
        longitudes, latitudes = transformer.transform(
            [point.x for point in route.points],
            [point.y for point in route.points],
            direction=TransformDirection.INVERSE,
        )
        gps_points = [
            GPSCoordinate(latitude=latitude, longitude=longitude)
            for longitude, latitude in zip(longitudes, latitudes, strict=True)
        ]

        gps_routes.append(
            Route(
                count=route.count,
                points=gps_points,
                members=route.members,
            )
        )

    return gps_routes
