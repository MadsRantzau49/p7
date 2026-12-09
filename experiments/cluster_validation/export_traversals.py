"""Step 1: extract the traversals of the Porto NF1 queries with the system's own query and save them.

Run with the DATABASE_* environment variables pointing at the database, for example through the tunnel:
    DATABASE_HOST=localhost DATABASE_PORT=15432 DATABASE_NAME=p7 DATABASE_USER=postgres \
        python experiments/cluster_validation/export_traversals.py
"""

import json
from datetime import time

from common import OUTPUT, QUERIES
from database.connection import create_db_connection
from database.repositories.trajectory_repository import TrajectoryRepository
from models.bounding_box import BoundingBox
from models.date_range import DateRange
from services.subtrajectory_service import SubtrajectoryService


def main() -> None:
    """Extract and save the traversals of every query."""
    OUTPUT.mkdir(exist_ok=True)
    result = {}
    with create_db_connection() as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        service = SubtrajectoryService(TrajectoryRepository(connection))
        for name, (area_a, area_b, hour) in QUERIES.items():
            subtrajectories = service.find_subtrajectories(
                BoundingBox(*area_a), BoundingBox(*area_b), DateRange(), time(hour), time(hour + 4)
            )
            # Keep the order returned by the query: this is the "database order" of the experiment.
            result[name] = [
                {
                    "trajectory_id": s.trajectory_id,
                    "exit_a_time": s.exit_a_time.isoformat(),
                    "entry_b_time": s.entry_b_time.isoformat(),
                    "points": [[p.longitude, p.latitude, p.point_timestamp.isoformat()] for p in s.points],
                }
                for s in subtrajectories
            ]
            points = sum(len(t["points"]) for t in result[name])
            print(f"{name}: {len(result[name])} traversals, {points} points")
    (OUTPUT / "traversals.json").write_text(json.dumps(result))


if __name__ == "__main__":
    main()
