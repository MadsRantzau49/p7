"""Measure PostgreSQL execution and candidate counts separately from the browser/API."""

import argparse
from datetime import date, time
from statistics import median

from _common import append_json, check_dataset, new_run, summary
from workloads import CASES, DATE_CASES, WINDOWS


def run():
    """Explain the actual extraction SQL six times; count candidates outside the timed queries."""
    from database.connection import create_db_connection
    from database.repositories.trajectory_repository import TrajectoryRepository
    from models.bounding_box import BoundingBox
    from psycopg import sql

    counts = check_dataset()
    out = new_run("database")
    lines = []
    with create_db_connection() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        for city, case in CASES.items():
            a, b = (BoundingBox(*coords) for coords in case["narrow"])
            for start, end in WINDOWS:
                query, params = TrajectoryRepository._subtrajectory_statement(
                    a, b, None, None, time.fromisoformat(start), time.fromisoformat(end)
                )
                times = []
                for repeat in range(6):
                    result = conn.execute(
                        sql.SQL("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ") + query, params
                    ).fetchone()
                    assert result is not None
                    plan = result[0][0]
                    times.append(plan["Execution Time"] / 1000)
                    append_json(out / "plans.jsonl", dict(city=city, start=start, repeat=repeat, plan=plan))
                lines.append(f"{city} {start}–{end}: DB median={median(times[1:]):.3f}s")
            for area in ("narrow", "wide"):
                a, b = case[area]
                box = """stbox(ST_MakeEnvelope(%s,%s,%s,%s,4326),
                    span(COALESCE(%s::date::timestamp AT TIME ZONE 'UTC' - interval '1 day',
                                  '-infinity'::timestamptz),
                         COALESCE(%s::date::timestamp AT TIME ZONE 'UTC' + interval '2 days',
                                  'infinity'::timestamptz)))"""
                for start, end, _ in [(None, None, None), *DATE_CASES[city][area]]:
                    dates = tuple(date.fromisoformat(d) if d else None for d in (start, end))
                    result = conn.execute(
                        f"SELECT count(*) FROM trajectories WHERE trip && {box} AND trip && {box}",
                        (*a, *dates, *b, *dates),
                    ).fetchone()
                    assert result is not None
                    count = result[0]
                    append_json(
                        out / "candidates.jsonl",
                        dict(
                            city=city, area=area, start=start, end=end, candidates=count, stored=counts[city]
                        ),
                    )
                    lines.append(f"{city} {area} {start}–{end}: candidates={count}")
    summary(out, lines)


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    run()
