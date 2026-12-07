from __future__ import annotations

import math
from array import array
from dataclasses import dataclass, field
from datetime import date, datetime, time
from functools import cached_property
from itertools import pairwise
from typing import Annotated

from pydantic import BaseModel, Field

Longitude = Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]
Latitude = Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]


@dataclass
class GPSCoordinate:
    """Geographic latitude and longitude, both expressed in degrees."""

    latitude: float
    longitude: float


@dataclass
class ProjectedPoint:
    """Cartesian x and y coordinates in the shared projected system, in metres."""

    x: float
    y: float


@dataclass
class ClusterMember:
    """Identify a subtrajectory by its trajectory ID and crossing timestamps."""

    trajectory_id: int
    exit_a_time: datetime
    entry_b_time: datetime


@dataclass
class ProjectedSubtrajectory:
    """A subtrajectory represented by projected coordinates in metres."""

    trajectory_id: int
    exit_a_time: datetime
    entry_b_time: datetime
    projected_points: list[ProjectedPoint]

    @property
    def member(self) -> ClusterMember:
        """Return the identity of this subtrajectory for cluster membership."""
        return ClusterMember(self.trajectory_id, self.exit_a_time, self.entry_b_time)


@dataclass
class ProjectedRoute:
    """A representative route in metres with its distinct trajectory count and members."""

    points: list[ProjectedPoint]
    count: int
    members: list[ClusterMember] = field(default_factory=list)


@dataclass
class Route:
    """A representative route in geographical coordinates with its distinct trajectory count and members."""

    points: list[GPSCoordinate]
    count: int
    members: list[ClusterMember] = field(default_factory=list)


@dataclass
class Polyline:
    """A sequence of projected points with precomputed segment and cumulative lengths."""

    points: list[ProjectedPoint]
    segment_lengths: array
    cumulative_lengths: array

    @classmethod
    def from_points(cls, points: list[ProjectedPoint]) -> Polyline:
        """Build a polyline, computing every segment length and the running total once."""
        segment_lengths = array("d")
        cumulative_lengths = array("d", [0.0])
        for start, end in pairwise(points):
            length = math.hypot(end.x - start.x, end.y - start.y)
            segment_lengths.append(length)
            cumulative_lengths.append(cumulative_lengths[-1] + length)
        return cls(points, segment_lengths, cumulative_lengths)

    @property
    def segment_count(self) -> int:
        """Number of segments (one fewer than the number of points)."""
        return len(self.segment_lengths)

    @property
    def total_length(self) -> float:
        """Length of the whole polyline, in metres."""
        return self.cumulative_lengths[-1]

    @cached_property
    def segment_vectors(self) -> list[tuple[float, float, float]]:
        """Cache each segment's direction and squared norm for repeated matching."""
        vectors = []
        for start, end in pairwise(self.points):
            dx, dy = end.x - start.x, end.y - start.y
            vectors.append((dx, dy, dx * dx + dy * dy))
        return vectors


@dataclass
class ClusteredSubtrajectory:
    """One member of a cluster: its identity and its projected polyline."""

    member: ClusterMember
    polyline: Polyline


@dataclass(frozen=True)
class Cluster:
    """A cluster containing a fixed anchor and the identities of its members."""

    representative: Polyline
    members: list[ClusterMember] = field(default_factory=list)


class ClusterMemberRequest(BaseModel):
    """One cluster member, as returned in a route and sent back to fetch its subtrajectory."""

    trajectory_id: int
    exit_a_time: datetime
    entry_b_time: datetime


class ClusterSubtrajectoriesRequest(BaseModel):
    """The original query plus the members of one cluster to fetch the subtrajectories for.

    A and B are given as bounding boxes (minimum and maximum corners), matching the query that
    produced the routes.
    """

    a_longitude: Longitude
    a_latitude: Latitude
    a_max_longitude: Longitude
    a_max_latitude: Latitude
    b_longitude: Longitude
    b_latitude: Latitude
    b_max_longitude: Longitude
    b_max_latitude: Latitude
    members: list[ClusterMemberRequest]
    start_date: date | None = None
    end_date: date | None = None
    start_time: time | None = None
    end_time: time | None = None


@dataclass
class ClusterSubtrajectory:
    """One subtrajectory of a cluster, returned when the cluster is opened on the map."""

    trajectory_id: int
    points: list[GPSCoordinate]
