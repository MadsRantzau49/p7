from collections.abc import Generator, Iterator
from contextlib import closing, contextmanager
from datetime import date, time
from typing import Any, cast

from helpers.time_helper import to_utc_iso
from models.bounding_box import BoundingBox
from models.uniformed_trajectories import UniformedTrajectories
from psycopg import Connection, sql
from psycopg.rows import dict_row
from services.logging import Logging


class TrajectoryRepository(Logging):
    def __init__(self, connection: Connection):
        self.connection = connection

    def insert_trajectories(self, dataset_id: int, trajectories: list[UniformedTrajectories]) -> list[int]:
        """Insert cleaned trajectories as MobilityDB trips and return their IDs in insertion order."""
        cursor = self.connection.cursor()

        try:
            values = []
            for trajectory in trajectories:
                instants = []

                for point in trajectory.points:
                    instants.append(
                        f"POINT({point.longitude} {point.latitude})@{to_utc_iso(point.point_timestamp)}"
                    )

                trip = "SRID=4326;[" + ", ".join(instants) + "]"
                values.append((dataset_id, trajectory.vehicle_id, trajectory.vehicle_type.value, trip))

            cursor.executemany(
                (
                    "INSERT INTO trajectories (dataset_id, vehicle_id, vehicle_type, trip) "
                    "VALUES (%s, %s, %s, %s) "
                    "RETURNING trajectory_id"
                ),
                values,
                returning=True,
            )

            trajectory_ids = []
            for result in cursor.results():
                for row in result.fetchall():
                    trajectory_ids.append(row[0])

            return trajectory_ids
        except Exception as error:
            print(f"Failed to insert trajectories: {error}")
            raise
        finally:
            cursor.close()

    def get_subtrajectories(
        self,
        box_a: BoundingBox,
        box_b: BoundingBox,
        start_date: date | None,
        end_date: date | None,
        start_time: time | None = None,
        end_time: time | None = None,
        trajectory_ids: list[int] | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve extracted subtrajectory rows as a list."""
        with self.stream_subtrajectories(
            box_a, box_b, start_date, end_date, start_time, end_time, trajectory_ids=trajectory_ids
        ) as rows:
            return list(rows)

    @contextmanager
    def stream_subtrajectories(
        self,
        box_a: BoundingBox,
        box_b: BoundingBox,
        start_date: date | None,
        end_date: date | None,
        start_time: time | None = None,
        end_time: time | None = None,
        trajectory_ids: list[int] | None = None,
    ) -> Iterator[Iterator[dict[str, Any]]]:
        """Stream extracted subtrajectory rows without buffering the full result."""
        self.log_heading()
        query, values = self._subtrajectory_statement(
            box_a, box_b, start_date, end_date, start_time, end_time, trajectory_ids
        )
        # Transfer GPS point arrays in PostgreSQL's binary format.
        with self.connection.cursor(row_factory=dict_row, binary=True) as cursor:
            stream = cast(Generator[dict[str, Any], None, None], cursor.stream(query, values))
            with closing(stream):
                yield stream

    @staticmethod
    def _subtrajectory_statement(
        box_a: BoundingBox,
        box_b: BoundingBox,
        start_date: date | None,
        end_date: date | None,
        start_time: time | None,
        end_time: time | None,
        trajectory_ids: list[int] | None = None,
    ) -> tuple[sql.Composed, dict[str, float | date | time | list[int] | None]]:
        area_a = sql.SQL("ST_MakeEnvelope(%(a_min_lon)s, %(a_min_lat)s, %(a_max_lon)s, %(a_max_lat)s, 4326)")
        area_b = sql.SQL("ST_MakeEnvelope(%(b_min_lon)s, %(b_min_lat)s, %(b_max_lon)s, %(b_max_lat)s, 4326)")
        search_window = sql.SQL("""
                span(
                    COALESCE((%(start_date)s::timestamp AT TIME ZONE 'UTC') - INTERVAL '1 day',
                             '-infinity'::timestamptz),
                    COALESCE((%(end_date)s::timestamp AT TIME ZONE 'UTC') + INTERVAL '2 days',
                             'infinity'::timestamptz)
                )
            """)

        time_filter = sql.SQL("")
        if start_time is not None or end_time is not None:
            start_time = start_time or time.min
            end_time = end_time or time.max
            exit_a_local_time = "(startTimestamp(piece) AT TIME ZONE time_zone)::time"
            if start_time <= end_time:
                condition = f"{exit_a_local_time} BETWEEN %(start_time)s AND %(end_time)s"
            else:
                condition = f"({exit_a_local_time} >= %(start_time)s OR {exit_a_local_time} <= %(end_time)s)"
            time_filter = sql.SQL("AND " + condition)

        id_filter = sql.SQL("")
        if trajectory_ids is not None:
            id_filter = sql.SQL("AND trajectories.trajectory_id = ANY(%(trajectory_ids)s::bigint[])")

        query = sql.SQL("""
            WITH pieces AS (
                SELECT trajectories.trajectory_id,
                       trajectories.trip,
                       cities.time_zone,
                       unnest(sequences(minusGeometry(trajectories.trip,
                                                      ST_Union({area_a}, {area_b})))) AS piece
                FROM trajectories
                         JOIN datasets USING (dataset_id)
                         JOIN cities USING (city_id)
                WHERE trajectories.trip && stbox({area_a}, {search_window})
                  AND trajectories.trip && stbox({area_b}, {search_window})
                  {id_filter})
            SELECT trajectory_id,
                   time_zone,
                   startTimestamp(piece)   AS exit_a_time,
                   endTimestamp(piece)     AS entry_b_time,
                   ST_X(startValue(piece)) AS exit_a_longitude,
                   ST_Y(startValue(piece)) AS exit_a_latitude,
                   ST_X(endValue(piece))   AS entry_b_longitude,
                   ST_Y(endValue(piece))   AS entry_b_latitude,
                   inner_points.longitudes,
                   inner_points.latitudes,
                   inner_points.point_timestamps
            FROM pieces
                     CROSS JOIN LATERAL (
                SELECT COALESCE(array_agg(ST_X(getValue(instant)) ORDER BY getTimestamp(instant)),
                                '{{}}') AS longitudes,
                       COALESCE(array_agg(ST_Y(getValue(instant)) ORDER BY getTimestamp(instant)),
                                '{{}}') AS latitudes,
                       COALESCE(array_agg(getTimestamp(instant) ORDER BY getTimestamp(instant)),
                                '{{}}') AS point_timestamps
                FROM unnest(instants(piece)) AS instant
                WHERE getTimestamp(instant) > startTimestamp(piece)
                  AND getTimestamp(instant) < endTimestamp(piece)
                ) AS inner_points
            WHERE startTimestamp(piece) > startTimestamp(trip)
              AND endTimestamp(piece) < endTimestamp(trip)
              AND ST_Distance(startValue(piece), {area_a}) < ST_Distance(startValue(piece), {area_b})
              AND ST_Distance(endValue(piece), {area_b}) < ST_Distance(endValue(piece), {area_a})
              {time_filter}
            ORDER BY trajectory_id, exit_a_time
            """).format(
            area_a=area_a,
            area_b=area_b,
            search_window=search_window,
            time_filter=time_filter,
            id_filter=id_filter,
        )

        return query, {
            "a_min_lon": box_a.min_longitude,
            "a_min_lat": box_a.min_latitude,
            "a_max_lon": box_a.max_longitude,
            "a_max_lat": box_a.max_latitude,
            "b_min_lon": box_b.min_longitude,
            "b_min_lat": box_b.min_latitude,
            "b_max_lon": box_b.max_longitude,
            "b_max_lat": box_b.max_latitude,
            "start_date": start_date,
            "end_date": end_date,
            "start_time": start_time,
            "end_time": end_time,
            "trajectory_ids": trajectory_ids,
        }
