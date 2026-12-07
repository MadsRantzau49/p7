"""Test 1: candidate breakdown for the Table 7.6 and NF1 searches (read-only).

For every search it runs the app's exact SQL (built by TrajectoryRepository._subtrajectory_statement)
and records:
  - candidates: trips passing both && conditions with the app's search window
  - their points, duration and bounding-box size
  - candidates with at least one A->B piece, and with at least one piece kept after the local-date filter
  - SQL rows (pieces) and traversals (rows whose local exit date is inside the dates)
  - candidates with the exact local window instead of the widened one
  - EXPLAIN (ANALYZE, BUFFERS): database time, index-scan time, pages from cache vs disk
    (run 1 kept separately, median of runs 2-6)

Usage: python test1.py [validate|run]
"""
import csv
import json
import sys
from datetime import date, time, timedelta
from pathlib import Path
from statistics import median

import psycopg
from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend/src"))
from database.repositories.trajectory_repository import TrajectoryRepository  # noqa: E402
from models.bounding_box import BoundingBox  # noqa: E402

CONNINFO = "host=localhost port=15432 dbname=p7 user=postgres"
OUT = Path(__file__).resolve().parent / "results"

# Copied from benchmark.py on origin/nf1_2: (west, south, east, north)
CORRIDORS = {
    "Porto": {
        "narrow": [(-8.63903045654297, 41.17012603929165, -8.60435485839844, 41.18692242290296),
                   (-8.621864318847658, 41.11893512913006, -8.588218688964846, 41.12617667363367)],
        "wide": [(-8.658943176269533, 41.16185546825105, -8.561439514160158, 41.188472641161425),
                 (-8.652420043945314, 41.12048695593398, -8.561782836914064, 41.14246722711796)],
    },
    "Beijing": {
        "narrow": [(116.398, 39.897, 116.415, 39.91), (116.43, 39.923, 116.449, 39.94)],
        "wide": [(116.35, 39.877, 116.452, 39.911), (116.349, 39.951, 116.452, 39.98)],
    },
}
TZ = {"Porto": "Europe/Lisbon", "Beijing": "Asia/Shanghai"}
D = date.fromisoformat
DATES = {
    "Porto": [(D("2013-07-01"), D("2013-07-10")), (D("2013-07-01"), D("2013-07-19")),
              (D("2013-07-01"), D("2013-08-09"))],
    "Beijing": [(D("2008-02-07"), D("2008-02-07")), (D("2008-02-06"), D("2008-02-07")),
                (D("2008-02-05"), D("2008-02-07"))],
}
# Traversal counts printed in the report (Tables 7.3 and 7.6), used to check the query matches the app.
EXPECTED = {
    "Porto wide 2013-07-01..2013-07-10": 1055, "Porto wide 2013-07-01..2013-07-19": 1961,
    "Porto wide 2013-07-01..2013-08-09": 3967, "Beijing narrow 2008-02-07..2008-02-07": 1191,
    "Beijing narrow 2008-02-06..2008-02-07": 2492, "Beijing narrow 2008-02-05..2008-02-07": 4477,
    "Porto NF1 10-14": 323, "Porto NF1 15-19": 330, "Beijing NF1 10-14": 2179, "Beijing NF1 15-19": 2742,
}


def searches():
    """Table 7.6 dates on both corridors in both cities, then the four NF1 searches."""
    for city in ("Porto", "Beijing"):
        for corridor in ("wide", "narrow"):
            for start, end in DATES[city]:
                yield dict(city=city, corridor=corridor, start=start, end=end, t0=None, t1=None)
    for city in ("Porto", "Beijing"):
        for t0, t1 in ((time(10), time(14)), (time(15), time(19))):
            yield dict(city=city, corridor="narrow", start=None, end=None, t0=t0, t1=t1, nf1=True)


def expected(s):
    return EXPECTED.get(label(s))


def label(s):
    if s.get("nf1"):
        return f"{s['city']} NF1 {s['t0']:%H}-{s['t1']:%H}"
    return f"{s['city']} {s['corridor']} {s['start']}..{s['end']}"


def statement(s):
    a, b = (BoundingBox(*box) for box in CORRIDORS[s["city"]][s["corridor"]])
    return TrajectoryRepository._subtrajectory_statement(a, b, s["start"], s["end"], s["t0"], s["t1"])


def boxes(s):
    a, b = CORRIDORS[s["city"]][s["corridor"]]
    return dict(a0=a[0], a1=a[1], a2=a[2], a3=a[3], b0=b[0], b1=b[1], b2=b[2], b3=b[3])


# Candidates for a given time span, with their size. Same && conditions as the app query.
CANDIDATES = """
WITH c AS (
  SELECT trip FROM trips
  WHERE trip && stbox(ST_MakeEnvelope(%(a0)s,%(a1)s,%(a2)s,%(a3)s,4326), {span})
    AND trip && stbox(ST_MakeEnvelope(%(b0)s,%(b1)s,%(b2)s,%(b3)s,4326), {span}))
SELECT count(*),
       coalesce(sum(numInstants(trip)), 0),
       avg(extract(epoch FROM duration(trip)) / 60),
       avg(ST_Distance(ST_MakePoint(Xmin(stbox(trip)), Ymin(stbox(trip)))::geography,
                       ST_MakePoint(Xmax(stbox(trip)), Ymin(stbox(trip)))::geography) / 1000),
       avg(ST_Distance(ST_MakePoint(Xmin(stbox(trip)), Ymin(stbox(trip)))::geography,
                       ST_MakePoint(Xmin(stbox(trip)), Ymax(stbox(trip)))::geography) / 1000)
FROM c
"""
APP_SPAN = """span(COALESCE((%(start)s::timestamp AT TIME ZONE 'UTC') - INTERVAL '1 day', '-infinity'::timestamptz),
                  COALESCE((%(end)s::timestamp AT TIME ZONE 'UTC') + INTERVAL '2 days', 'infinity'::timestamptz))"""
EXACT_SPAN = """span(COALESCE(%(start)s::timestamp AT TIME ZONE %(tz)s, '-infinity'::timestamptz),
                    COALESCE((%(end)s::timestamp + INTERVAL '1 day') AT TIME ZONE %(tz)s, 'infinity'::timestamptz))"""


def find_index_nodes(plan, found):
    if plan.get("Index Name") == "idx_trips_trip":
        found.append(plan)
    for child in plan.get("Plans", []):
        find_index_nodes(child, found)
    return found


def explain(cur, query, values):
    cur.execute(sql.SQL("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ") + query, values)
    result = cur.fetchone()[0]
    result = result if isinstance(result, list) else json.loads(result)
    top = result[0]
    plan = top["Plan"]
    nodes = find_index_nodes(plan, [])
    return dict(
        db_ms=top["Execution Time"],
        index_ms=sum(n["Actual Total Time"] * n["Actual Loops"] for n in nodes),
        index_nodes=len(nodes),
        index_type=",".join(sorted({n["Node Type"] for n in nodes})),
        hit=plan.get("Shared Hit Blocks", 0),
        read=plan.get("Shared Read Blocks", 0),
        rows=plan["Actual Rows"],
    )


def measure(conn, s, runs):
    query, values = statement(s)
    v = dict(values, **boxes(s), tz=TZ[s["city"]], start=s["start"], end=s["end"])
    row = dict(search=label(s), city=s["city"], corridor=s["corridor"], start=s["start"], end=s["end"],
               t0=s["t0"], t1=s["t1"])
    with conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        # Pieces returned by the app query, and how many survive the service's local-date filter.
        cur.execute(sql.SQL("""
            SELECT count(*), count(DISTINCT trajectory_id),
                   count(*) FILTER (WHERE (exit_a_time AT TIME ZONE time_zone)::date
                                          BETWEEN coalesce(%(start)s, '-infinity'::date)
                                              AND coalesce(%(end)s, 'infinity'::date)),
                   count(DISTINCT trajectory_id) FILTER (WHERE (exit_a_time AT TIME ZONE time_zone)::date
                                          BETWEEN coalesce(%(start)s, '-infinity'::date)
                                              AND coalesce(%(end)s, 'infinity'::date)),
                   coalesce(sum(cardinality(longitudes)) FILTER (WHERE (exit_a_time AT TIME ZONE time_zone)::date
                                          BETWEEN coalesce(%(start)s, '-infinity'::date)
                                              AND coalesce(%(end)s, 'infinity'::date)), 0)
            FROM (""") + query + sql.SQL(") AS app"), v)
        (row["sql_rows"], row["cand_with_piece"], row["traversals"], row["cand_with_traversal"],
         row["interior_points"]) = cur.fetchone()
        for name, span in (("", APP_SPAN), ("exact_", EXACT_SPAN)):
            cur.execute(CANDIDATES.format(span=span), v)
            count, points, minutes, width, height = cur.fetchone()
            row[f"{name}candidates"] = count
            if not name:
                row.update(cand_points=points, cand_avg_points=points / count if count else 0,
                           cand_avg_minutes=float(minutes or 0), cand_avg_width_km=float(width or 0),
                           cand_avg_height_km=float(height or 0))
        timings = [explain(cur, query, values) for _ in range(runs)]
        conn.rollback()
    first, rest = timings[0], timings[1:] or timings
    row.update({f"first_{k}": first[k] for k in ("db_ms", "index_ms", "hit", "read")})
    for k in ("db_ms", "index_ms", "hit", "read"):
        row[f"med_{k}"] = median(t[k] for t in rest)
    row["index_type"] = first["index_type"]
    row["index_nodes"] = first["index_nodes"]
    row["explain_rows"] = first["rows"]
    row["expected_traversals"] = expected(s)
    return row


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "validate"
    OUT.mkdir(exist_ok=True)
    todo = list(searches())
    if mode == "validate":
        todo = [todo[0], todo[3]]  # Porto wide 10 days, Beijing narrow 1 day
    runs = 1 if mode == "validate" else 6
    path = OUT / f"test1_{mode}.csv"
    with psycopg.connect(CONNINFO, application_name="claude_test1") as conn:
        for s in todo:
            row = measure(conn, s, runs)
            ok = row["expected_traversals"] in (None, row["traversals"])
            print(f"{row['search']}: traversals {row['traversals']} (report {row['expected_traversals']})"
                  f"{'' if ok else '  MISMATCH'}, candidates {row['candidates']}, "
                  f"db {row['med_db_ms']:.0f} ms, index {row['med_index_ms']:.0f} ms", flush=True)
            with path.open("a", newline="") as f:
                w = csv.DictWriter(f, fieldnames=row)
                if f.tell() == 0:
                    w.writeheader()
                w.writerow(row)
    print(f"Saved {path}")


if __name__ == "__main__":
    main()
