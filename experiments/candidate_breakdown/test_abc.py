"""Tests A-C (read-only).

Areas (Porto uses its whole year, chosen 2026-12-04): square start and end areas of 250 m, 500 m, 1 km and 2 km, centred on the start and end areas of the
two corridors already used in the report (narrow and broad), in both cities. Dates: the longest ranges of
Table 7.6 (Porto 1 Jul-9 Aug 2013, Beijing 5-7 Feb 2008). No time-of-day filter, tolerance irrelevant here.

A  candidates, traversals and database time with the app's query (widened window)          -> area size vs city
C  the same query with the window limited to the selected local dates                       -> cost of the widening
B  on the exact-date candidates: how many a segment index / 10 boxes per trajectory would still return
   (computed per query with segments() and splitNStboxes(), no index is built)               -> what better boxes give

Usage: python test_abc.py [validate|run]
"""
import csv
import math
import re
import sys
from datetime import date
from pathlib import Path
from statistics import median

import psycopg
from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test1 import APP_SPAN, CANDIDATES, CONNINFO, CORRIDORS, EXACT_SPAN, TZ, explain  # noqa: E402

from database.repositories.trajectory_repository import TrajectoryRepository  # noqa: E402
from models.bounding_box import BoundingBox  # noqa: E402

OUT = Path(__file__).resolve().parent / "results"
SIZES_M = (250, 500, 1000, 2000)
DATES = {"Porto": (date(2013, 7, 1), date(2014, 6, 30)), "Beijing": (date(2008, 2, 5), date(2008, 2, 7))}
RUNS = 6  # first run kept apart, median of runs 2-6

# The app's widened window, exactly as written in trajectory_repository.py, and its replacement.
APP_WINDOW = re.compile(
    r"span\(\s*COALESCE\(\(%\(start_date\)s::timestamp AT TIME ZONE 'UTC'\) - INTERVAL '1 day',\s*"
    r"'-infinity'::timestamptz\),\s*COALESCE\(\(%\(end_date\)s::timestamp AT TIME ZONE 'UTC'\) \+ INTERVAL "
    r"'2 days',\s*'infinity'::timestamptz\)\s*\)")
EXACT_WINDOW = ("span(%(start_date)s::timestamp AT TIME ZONE %(tz)s, "
                "(%(end_date)s::timestamp + INTERVAL '1 day') AT TIME ZONE %(tz)s)")

BETTER_BOXES = """
WITH c AS (
  SELECT trip FROM trips
  WHERE trip && stbox(ST_MakeEnvelope(%(a0)s,%(a1)s,%(a2)s,%(a3)s,4326), {span})
    AND trip && stbox(ST_MakeEnvelope(%(b0)s,%(b1)s,%(b2)s,%(b3)s,4326), {span}))
SELECT count(*) FILTER (WHERE
         EXISTS (SELECT 1 FROM unnest(segments(trip)) s
                 WHERE s && stbox(ST_MakeEnvelope(%(a0)s,%(a1)s,%(a2)s,%(a3)s,4326), {span}))
     AND EXISTS (SELECT 1 FROM unnest(segments(trip)) s
                 WHERE s && stbox(ST_MakeEnvelope(%(b0)s,%(b1)s,%(b2)s,%(b3)s,4326), {span}))),
       count(*) FILTER (WHERE
         EXISTS (SELECT 1 FROM unnest(splitNStboxes(trip, 10)) x
                 WHERE x && stbox(ST_MakeEnvelope(%(a0)s,%(a1)s,%(a2)s,%(a3)s,4326), {span}))
     AND EXISTS (SELECT 1 FROM unnest(splitNStboxes(trip, 10)) x
                 WHERE x && stbox(ST_MakeEnvelope(%(b0)s,%(b1)s,%(b2)s,%(b3)s,4326), {span})))
FROM c
"""

COUNT_PIECES = """
SELECT count(*), count(DISTINCT trajectory_id),
       count(*) FILTER (WHERE (exit_a_time AT TIME ZONE time_zone)::date BETWEEN %(start)s AND %(end)s),
       count(DISTINCT trajectory_id) FILTER (WHERE (exit_a_time AT TIME ZONE time_zone)::date
                                             BETWEEN %(start)s AND %(end)s)
FROM ({query}) AS app
"""


def square(lon, lat, side_m):
    half = side_m / 2
    dlat = half / 111_320
    dlon = half / (111_320 * math.cos(math.radians(lat)))
    return (lon - dlon, lat - dlat, lon + dlon, lat + dlat)


def centre(box):
    w, s, e, n = box
    return (w + e) / 2, (s + n) / 2


def searches():
    for city in ("Porto", "Beijing"):
        for corridor in ("narrow", "wide"):
            ca, cb = (centre(b) for b in CORRIDORS[city][corridor])
            for size in SIZES_M:
                yield dict(city=city, corridor=corridor, size=size, a=square(*ca, size), b=square(*cb, size))


def measure(conn, s):
    start, end = DATES[s["city"]]
    tz = TZ[s["city"]]
    app_query, values = TrajectoryRepository._subtrajectory_statement(
        BoundingBox(*s["a"]), BoundingBox(*s["b"]), start, end, None, None)
    app_text = app_query.as_string(conn)
    exact_text, n = APP_WINDOW.subn(lambda _: EXACT_WINDOW, app_text)
    if n != 2:
        raise RuntimeError(f"Expected to replace the window twice, replaced {n}")
    a, b = s["a"], s["b"]
    v = dict(values, tz=tz, start=start, end=end, a0=a[0], a1=a[1], a2=a[2], a3=a[3],
             b0=b[0], b1=b[1], b2=b[2], b3=b[3])
    row = dict(city=s["city"], corridor=s["corridor"], size_m=s["size"], start=start, end=end,
               a=";".join(f"{x:.6f}" for x in a), b=";".join(f"{x:.6f}" for x in b))
    with conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        for tag, text in (("app", app_text), ("exact", exact_text)):
            cur.execute(COUNT_PIECES.format(query=text), v)
            row[f"{tag}_rows"], row[f"{tag}_cand_with_piece"], row[f"{tag}_traversals"], \
                row[f"{tag}_cand_with_traversal"] = cur.fetchone()
        for tag, span in (("app", APP_SPAN), ("exact", EXACT_SPAN)):
            cur.execute(CANDIDATES.format(span=span), v)
            count, points, minutes, width, height = cur.fetchone()
            row[f"{tag}_candidates"] = count
            if tag == "exact":
                row.update(cand_avg_points=float(points) / count if count else 0,
                           cand_avg_minutes=float(minutes or 0), cand_avg_width_km=float(width or 0),
                           cand_avg_height_km=float(height or 0))
        cur.execute(BETTER_BOXES.format(span=EXACT_SPAN), v)
        row["segment_candidates"], row["box10_candidates"] = cur.fetchone()
        for tag, text in (("app", app_text), ("exact", exact_text)):
            timings = [explain(cur, sql.SQL(text), v) for _ in range(RUNS)]
            row[f"{tag}_first_db_ms"] = timings[0]["db_ms"]
            for k in ("db_ms", "index_ms", "hit", "read"):
                row[f"{tag}_{k}"] = median(t[k] for t in timings[1:])
        conn.rollback()
    return row


def check(row):
    problems = []
    if row["exact_traversals"] != row["app_traversals"]:
        problems.append("exact window changed the traversals")
    if not row["exact_cand_with_traversal"] <= row["segment_candidates"] <= row["box10_candidates"] \
            <= row["exact_candidates"] <= row["app_candidates"]:
        problems.append("candidate counts out of order")
    return problems


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "validate"
    todo = list(searches())
    if mode == "validate":
        todo = [todo[1], todo[9]]  # Porto narrow 500 m, Beijing narrow 500 m
    OUT.mkdir(exist_ok=True)
    path = OUT / f"test_abc_{mode}.csv"
    with psycopg.connect(CONNINFO, application_name="claude_test_abc") as conn:
        for s in todo:
            row = measure(conn, s)
            problems = check(row)
            print(f"{row['city']} {row['corridor']} {row['size_m']} m: trav {row['app_traversals']}, "
                  f"cand app {row['app_candidates']} exact {row['exact_candidates']} "
                  f"10 boxes {row['box10_candidates']} segments {row['segment_candidates']}, "
                  f"db app {row['app_db_ms']:.0f} exact {row['exact_db_ms']:.0f} ms"
                  + (f"  PROBLEM: {problems}" if problems else ""), flush=True)
            with path.open("a", newline="") as f:
                w = csv.DictWriter(f, fieldnames=row)
                if f.tell() == 0:
                    w.writeheader()
                w.writerow(row)
    print(f"Saved {path}")


if __name__ == "__main__":
    main()
