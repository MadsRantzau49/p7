"""Build one spatiotemporal box per segment from a random sample of the raw datasets.

Writes porto.csv and beijing.csv with columns traj_id, box (MobilityDB stbox text).
Only used to measure the bytes per index entry of a segment-level GiST index.
"""
import csv
import json
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA = Path(sys.argv[1])
OUT = Path(sys.argv[2])
random.seed(7)
csv.field_size_limit(10**9)


def box(x1, y1, t1, x2, y2, t2):
    return (f"SRID=4326;STBOX XT((({min(x1, x2)},{min(y1, y2)}),({max(x1, x2)},{max(y1, y2)})),"
            f"[{t1.isoformat()},{t2.isoformat()}])")


def write_segments(writer, traj_id, points):
    for (x1, y1, t1), (x2, y2, t2) in zip(points, points[1:]):
        writer.writerow((traj_id, box(x1, y1, t1, x2, y2, t2)))
    return max(len(points) - 1, 0)


# Porto: random 2 % of the trips, one point every 15 s from the start timestamp.
porto_segments = 0
with open(DATA / "porto/train.csv", newline="") as source, open(OUT / "porto.csv", "w", newline="") as out:
    writer = csv.writer(out)
    for traj_id, row in enumerate(csv.DictReader(source)):
        if random.random() >= 0.02:
            continue
        start = datetime.fromtimestamp(int(row["TIMESTAMP"]), tz=timezone.utc)
        coords = json.loads(row["POLYLINE"])
        points = [(x, y, start + timedelta(seconds=15 * i)) for i, (x, y) in enumerate(coords)]
        porto_segments += write_segments(writer, traj_id, points)

# Beijing: random 3 % of the taxis, split like the parser (new local date or gap over 30 min).
beijing_segments = 0
files = sorted((DATA / "beijing/release/taxi_log_2008_by_id").glob("*.txt"))
shanghai = timezone(timedelta(hours=8))
traj_id = 0
with open(OUT / "beijing.csv", "w", newline="") as out:
    writer = csv.writer(out)
    for path in random.sample(files, k=round(0.03 * len(files))):
        rows = []
        for line in path.read_text().splitlines():
            _, stamp, lon, lat = line.split(",")
            local = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=shanghai)
            rows.append((float(lon), float(lat), local))
        rows.sort(key=lambda p: p[2])
        current = []
        for point in rows:
            if current and point[2] <= current[-1][2]:
                continue  # same or earlier timestamp, the cleaning would drop it
            if current and (point[2].date() != current[-1][2].date()
                            or point[2] - current[-1][2] > timedelta(minutes=30)):
                beijing_segments += write_segments(writer, traj_id, current)
                traj_id += 1
                current = []
            current.append(point)
        beijing_segments += write_segments(writer, traj_id, current)
        traj_id += 1

print(f"porto segments={porto_segments} beijing segments={beijing_segments}")
