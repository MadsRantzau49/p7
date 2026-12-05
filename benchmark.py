"""UCloud map and NF1/NF2 benchmark. See README-UCloud.md for setup and commands."""
import csv
import gc
import os
import platform
import random
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "backend/src"))
WINDOWS = (("10:00", "14:00"), ("15:00", "19:00"))
SIZES = (1024, 2048, 4096, 8192)

# Frozen after counting departures by local date, before collecting timings.
# Each city is searched with both its narrow (small) and wide (large) areas.
DATE_CASES = {
    "Porto": {
        "wide": [("2013-07-01", "2013-07-10", 1055), ("2013-07-01", "2013-07-19", 1961),
                 ("2013-07-01", "2013-08-09", 3967)],
        "narrow": [("2013-07-01", "2013-07-10", 41), ("2013-07-01", "2013-07-19", 77),
                   ("2013-07-01", "2013-08-09", 153)],
    },
    "Beijing": {
        "narrow": [("2008-02-07", "2008-02-07", 1191), ("2008-02-06", "2008-02-07", 2492),
                   ("2008-02-05", "2008-02-07", 4477)],
        "wide": [("2008-02-07", "2008-02-07", 4116), ("2008-02-06", "2008-02-07", 8457),
                 ("2008-02-05", "2008-02-07", 14979)],
    },
}
# Each box is (west, south, east, north). NF1 compares both windows on the narrow corridor.
CASES = {
    "Porto": {
        "narrow": [(-8.63903045654297, 41.17012603929165, -8.60435485839844, 41.18692242290296),
                   (-8.621864318847658, 41.11893512913006, -8.588218688964846, 41.12617667363367)],
        "wide": [(-8.658943176269533, 41.16185546825105, -8.561439514160158, 41.188472641161425),
                 (-8.652420043945314, 41.12048695593398, -8.561782836914064, 41.14246722711796)],
        "expected": (323, 330),
    },
    "Beijing": {
        "narrow": [(116.398, 39.897, 116.415, 39.91), (116.43, 39.923, 116.449, 39.94)],
        "wide": [(116.35, 39.877, 116.452, 39.911), (116.349, 39.951, 116.452, 39.98)],
        "expected": (2179, 2742),
    },
}


def serve(port):
    """Serve the existing frontend and API on one loopback port."""
    import uvicorn
    from fastapi.staticfiles import StaticFiles
    from main import app

    app.mount("/", StaticFiles(directory=ROOT / "frontend/dist", html=True))
    uvicorn.run(app, host="127.0.0.1", port=port)


def save(path, row):
    """Append one completed observation so an interrupted run remains inspectable."""
    with path.open("a", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=row)
        if file.tell() == 0:
            writer.writeheader()
        writer.writerow(row)


def select_areas(page, boxes):
    """Use the production Leaflet picker with exact coordinates, before the timed click."""
    page.wait_for_function("() => window.testMap && !document.querySelector('.left-column-controls').inert")
    bounds = [[lat, lon] for w, s, e, n in boxes for lat, lon in [(s, w), (n, e)]]
    page.evaluate("bounds => testMap.fitBounds(bounds,{animate:false,padding:[120,120]})", bounds)
    for button, (w, s, e, n) in zip(("Select starting area on map", "Select destination area on map"),
                                     boxes, strict=True):
        page.get_by_role("button", name=button).click()
        for i, point in enumerate(((w, s), (e, n))):
            page.evaluate("([lng,lat]) => testMap.fire('click',{latlng:{lat,lng}})", point)
            page.get_by_text("Click the opposite corner.", exact=True).wait_for(
                state="hidden" if i else "visible")
    page.wait_for_function("""() => document.querySelectorAll('.leaflet-tile-loaded').length > 0 &&
      [...document.querySelectorAll('.leaflet-tile')].every(t => t.complete && t.naturalWidth)""")


# Both marks belong to Chromium's performance clock. Check the actual map layers, not a network-idle event.
ARM_CLICK = """() => {
  const old = new Set(document.querySelectorAll('.count-label'));
  window.paint = null;
  document.querySelector('.find-button').addEventListener('click', event => {
    function check() {
      const box = testMap.getContainer().getBoundingClientRect();
      const labels = [...document.querySelectorAll('.count-label')];
      const paths = document.querySelectorAll('.leaflet-overlay-pane path[fill="none"]');
      const fresh = labels.some(e => {const r = e.getBoundingClientRect(); return !old.has(e) && r.width &&
        r.left < box.right && r.right > box.left && r.top < box.bottom && r.bottom > box.top});
      if (!fresh || paths.length !== labels.length || document.querySelector('.map-busy') ||
          [...document.querySelectorAll('.leaflet-tile')].some(t => !t.complete || !t.naturalWidth))
        return requestAnimationFrame(check);
      requestAnimationFrame(() => {window.paint = [event.timeStamp, performance.now(), labels.length]});
    }
    requestAnimationFrame(check);
  }, {capture:true, once:true});
}"""


def search_pages(ctx, url, city, repeat, date_scaling):
    """Keep NF1's comparison pair together; start each date query on its own clean map."""
    if date_scaling:
        for corridor, ranges in DATE_CASES[city].items():
            # Rotate size order across rounds to avoid always timing the largest query last.
            for start, end, expected in ranges[repeat % 3:] + ranges[:repeat % 3]:
                page = ctx.new_page()
                page.goto(url)
                select_areas(page, CASES[city][corridor])
                page.get_by_label("From date", exact=True).fill(start)
                page.get_by_label("To date", exact=True).fill(end)
                yield page, start, end, expected, [], corridor
                page.close()
    else:
        page = ctx.new_page()
        page.goto(url)
        select_areas(page, CASES[city]["narrow"])
        combined = []
        for i, (start, end) in enumerate(WINDOWS):
            if i:
                page.get_by_role("button", name="Compare", exact=True).click()
            page.get_by_label("From", exact=True).fill(start)
            page.get_by_label("To", exact=True).fill(end)
            yield page, start, end, CASES[city]["expected"][i], combined, "narrow"
        page.close()


def latency(out, port, date_scaling=False):
    """Time six clicks per query and validate both the workload and the displayed result."""
    from playwright.sync_api import sync_playwright

    url = f"http://127.0.0.1:{port}"
    log = out / "api.log"
    records = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1920, "height": 1080})
        ctx.set_default_timeout(120_000)
        # Leaflet publishes L before React creates its map. Capture that map in the test browser only.
        ctx.add_init_script("""Object.defineProperty(window,'L',{configurable:true,set(L){
          Object.defineProperty(window,'L',{value:L,writable:true,configurable:true});
          L.Map.addInitHook(function(){window.testMap=this});
        }})""")
        for repeat in range(6):
            for city in CASES:
                for page, start, end, count, combined, corridor in search_pages(ctx, url, city, repeat, date_scaling):
                    offset = log.stat().st_size
                    page.evaluate(ARM_CLICK)
                    with page.expect_response(lambda r: "/api/subtrajectories/get?" in r.url) as reply:
                        page.get_by_role("button", name="Find routes").click()
                    response = reply.value
                    if not response.ok:
                        raise RuntimeError(f"{city} {start}: HTTP {response.status}")
                    if date_scaling:
                        params = parse_qs(urlsplit(response.url).query)
                        if (params.get("start_date"), params.get("end_date"), params.get("epsilon")) != (
                                [start], [end], ["100"]) or "start_time" in params or "end_time" in params:
                            raise ValueError(f"Unexpected date-range query: {response.url}")
                    page.wait_for_function("() => window.paint")
                    click, ready, labels = page.evaluate("window.paint")
                    download = page.evaluate(
                        "u => performance.getEntriesByName(u).at(-1).responseEnd", response.url)
                    routes = response.json()
                    combined.extend(routes)
                    members = sum(len(r["members"]) for r in routes)
                    minimum = min(5, max(len(r["members"]) for r in combined))
                    expected = sum(len(r["members"]) >= minimum and len(r["points"]) >= 2 for r in combined)
                    if members != count or labels != expected or not click <= download <= ready:
                        raise ValueError(f"{city} {start}: unexpected workload, path count or browser timing")
                    with log.open("rb") as file:
                        file.seek(offset)
                        block = file.read().decode()
                    row = dict(city=city, corridor=corridor, start=start, end=end, repeat=repeat,
                               click_map_s=(ready - click) / 1000, after_download_s=(ready - download) / 1000,
                               traversals=members,
                               routes=len(routes), visible_paths=labels, json_bytes=len(response.body()),
                               browser=browser.version)
                    for key, pattern in {
                        "extract_s": r"Stream SQL rows and build subtrajectories took ([\d.]+)",
                        "cluster_s": r"Clustering total took ([\d.]+)",
                        "api_s": r"Find routes request took ([\d.]+)",
                        "input_points": r"including boundaries\): total=([\d,]+)",
                        "distinct_trips": r"SQL results: rows=\d+, distinct trajectories=(\d+)",
                    }.items():
                        value, = re.findall(pattern, block)
                        row[key] = float(value) if key.endswith("_s") else int(value.replace(",", ""))
                    save(out / ("date-scaling.csv" if date_scaling else "nf1.csv"), row)
                    records.append(row)
                    print(f"{city} {start}–{end}, run {repeat}: {row['click_map_s']:.3f} s", flush=True)
                    if repeat == 0:
                        tag = f"{start}_{end}" if date_scaling else start[:2]
                        page.screenshot(path=out / f"{city}-{tag}.png")
        browser.close()
    return records


def scaling(out):
    """Time the clustering service on exact nested doublings from each broad corridor."""
    from database.connection import create_db_connection
    from database.repositories.trajectory_repository import TrajectoryRepository
    from models.bounding_box import BoundingBox
    from models.date_range import DateRange
    from services.clustering_service import ClusteringService
    from services.subtrajectory_service import SubtrajectoryService

    records = []
    for city, case in CASES.items():
        with create_db_connection() as conn:
            service = SubtrajectoryService(TrajectoryRepository(conn))
            pool = service.find_subtrajectories(*(BoundingBox(*b) for b in case["wide"]), DateRange())
        indices = sorted(range(len(pool)), key=lambda i: len(pool[i].points))
        if len(pool) < max(SIZES):
            raise ValueError(f"Incomplete broad corridor: {city}, {len(pool)} traversals")
        rng = random.Random(42)
        bands = [indices[i*len(pool)//16:(i+1)*len(pool)//16] for i in range(16)]
        for band in bands:
            rng.shuffle(band)
        samples = {n: [pool[i] for i in sorted(i for b in bands for i in b[:n//16])] for n in SIZES}
        cluster = ClusteringService()
        for repeat in range(6):
            for n in rng.sample(SIZES, len(SIZES)):
                sample = samples[n]
                gc.collect()
                start = time.perf_counter()
                routes = cluster.find_routes(sample, epsilon=100)
                elapsed = time.perf_counter() - start
                if not routes or sum(len(r.members) for r in routes) != n:
                    raise ValueError("Incomplete clustering result")
                row = dict(city=city, n=n, repeat=repeat, seconds=elapsed,
                           points=sum(len(t.points) for t in sample), pool=len(pool), clusters=len(routes),
                           median_points=median(len(t.points) for t in sample))
                save(out / "nf2.csv", row)
                records.append(row)
                del routes
        pool.clear()
        del samples, sample
    return records


def check_dataset(out):
    """Measure candidate volume separately so counting does not warm either experiment."""
    from database.connection import create_db_connection

    box = "stbox(ST_MakeEnvelope(%s,%s,%s,%s,4326),span('-infinity'::timestamptz,'infinity'::timestamptz))"
    with create_db_connection() as conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute("SELECT city,count(*) FROM uniformed_trajectories GROUP BY city")
        stored = dict(cur.fetchall())
        cur.execute("SELECT count(*) FROM trips")
        if stored != {"Porto": 2012328, "Beijing": 349252} or cur.fetchone()[0] != sum(stored.values()):
            raise ValueError(f"Expected the full report datasets, found {stored}")
        for city, case in CASES.items():
            for kind in ("narrow", "wide"):
                a, b = case[kind]
                cur.execute(f"""SELECT count(*),sum(jsonb_array_length(u.points))
                    FROM trips t JOIN uniformed_trajectories u USING (trajectory_id)
                    WHERE t.trip && {box} AND t.trip && {box}""", (*a, *b))
                trips, points = cur.fetchone()
                save(out / "volume.csv", dict(city=city, corridor=kind, stored_trips=stored[city],
                                              candidate_trips=trips, candidate_points=points))


def date_summary(rows):
    """Summarise observed query volumes and median times without applying an NF2 threshold."""
    lines = ["End-to-end scaling (median of five, seconds)",
             "City | Areas | Dates | Traversals | Points | Extraction | Clustering | After download | Click to map"]
    for city, corridors in DATE_CASES.items():
        for corridor, ranges in corridors.items():
            for start, end, _ in ranges:
                group = [r for r in rows if r["repeat"] and
                         (r["city"], r["corridor"], r["start"], r["end"]) == (city, corridor, start, end)]
                if sorted(r["repeat"] for r in group) != list(range(1, 6)):
                    raise ValueError(f"Incomplete date-range measurements: {city} {corridor} {start} to {end}")
                volume, = {(r["traversals"], r["input_points"]) for r in group}
                values = [median(r[k] for r in group) for k in ("extract_s", "cluster_s", "after_download_s",
                                                                "click_map_s")]
                lines.append(f"{city} | {corridor} | {start} to {end} | {volume[0]} | {volume[1]} | " +
                             " | ".join(f"{v:.3f}" for v in values))
    return lines


def benchmark(dates_only=False):
    """Run on UCloud, keeping raw measurements and the verdict in a fresh ignored directory."""
    import logging

    mount = subprocess.check_output(["findmnt", "-rn", "-T", "/work/P7", "-o", "SOURCE"], text=True)
    if not mount.startswith("ucloud-"):
        raise RuntimeError("Run on the UCloud VM with /work/P7 mounted")
    out = ROOT / "runs" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out.mkdir(parents=True)
    print(f"Results: {out}", flush=True)
    logging.basicConfig(filename=out / "clustering.log", level=logging.INFO)
    port = 8518  # Separate from the human viewer; the benchmark owns this server and its log.
    with (out / "api.log").open("w") as log:
        server = subprocess.Popen([sys.executable, __file__, "_serve", str(port)], stdout=log, stderr=log)
        try:
            for _ in range(30):
                if server.poll() is not None:
                    raise RuntimeError(f"Server failed; see {out}/api.log")
                try:
                    with urlopen(f"http://127.0.0.1:{port}/api/subtrajectories/health", timeout=2):
                        break
                except OSError:
                    time.sleep(1)
            else:
                raise RuntimeError(f"Database/API unavailable; see {out}/api.log")
            if not dates_only:
                nf1 = latency(out, port)
            dates = latency(out, port, date_scaling=True)
        finally:
            server.terminate()
            server.wait()
    if dates_only:
        check_dataset(out)
        summary = "\n".join(date_summary(dates))
        (out / "summary.txt").write_text(summary + "\n")
        print(summary)
        return
    nf2 = scaling(out)
    check_dataset(out)
    lines = [f"Host: {platform.node()}, {os.cpu_count()} CPUs; Python {platform.python_version()}",
             "NF1 city/start: median of five / maximum of all six clicks (s)"]
    for city in CASES:
        for start, _ in WINDOWS:
            times = [r["click_map_s"] for r in nf1 if (r["city"], r["start"]) == (city, start)]
            lines.append(f"{city} {start}: {median(times[1:]):.3f} / {max(times):.3f}")
    lines.append("NF1: " + ("PASS" if all(r["click_map_s"] <= 10 for r in nf1) else "FAIL"))
    passed = True
    lines.append("NF2 city/size: median clustering (s), ratio to previous size")
    for city in CASES:
        prev = None
        for n in SIZES:
            t = median(r["seconds"] for r in nf2 if r["city"] == city and r["n"] == n and r["repeat"])
            lines.append(f"{city} {n}: {t:.3f}, " + (f"{t/prev:.3f}x" if prev else "-"))
            passed &= prev is None or t < 4*prev
            prev = t
    lines.append("NF2: " + ("PASS" if passed else "FAIL"))
    lines.extend(date_summary(dates))
    (out / "summary.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    if sys.argv[1:] == ["view"]:
        serve(8517)
    elif sys.argv[1:] == ["run"]:
        benchmark()
    elif sys.argv[1:] == ["dates"]:
        benchmark(dates_only=True)
    elif sys.argv[1:2] == ["_serve"]:
        serve(int(sys.argv[2]))
    else:
        sys.exit("Usage: python benchmark.py view | run | dates")
