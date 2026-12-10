"""NF1: six click-to-map measurements for each of the four predefined queries."""

import argparse
import csv
import logging
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from statistics import median
from typing import Any
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from _common import HERE, check_dataset, new_run, summary
from workloads import CASES, DATE_CASES, WINDOWS

PORT = 18518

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


def save(path, row):
    """Append a CSV observation immediately."""
    with path.open("a", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=row)
        if stream.tell() == 0:
            writer.writeheader()
        writer.writerow(row)


@contextmanager
def api_server(out):
    """Start an owned single-worker API, and stop it even if the benchmark fails."""
    # Refuse an occupied port instead of silently measuring somebody else's API.
    import socket

    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", PORT))
    with (out / "api.log").open("w") as log:
        server = subprocess.Popen(
            [sys.executable, str(HERE / "serve.py"), "--port", str(PORT)], stdout=log, stderr=log
        )
        try:
            for _ in range(60):
                if server.poll() is not None:
                    raise RuntimeError(f"API exited; see {out / 'api.log'}")
                try:
                    with urlopen(f"http://127.0.0.1:{PORT}/api/subtrajectories/health", timeout=2):
                        break
                except OSError:
                    time.sleep(0.5)
            else:
                raise RuntimeError(f"API/database unavailable; see {out / 'api.log'}")
            yield
        finally:
            server.terminate()
            server.wait()


def select_areas(page, boxes):
    """Use the production area picker with the exact report coordinates."""
    page.wait_for_function("() => window.testMap && !document.querySelector('.left-column-controls').inert")
    bounds = [[lat, lon] for w, s, e, n in boxes for lat, lon in [(s, w), (n, e)]]
    page.evaluate("bounds => testMap.fitBounds(bounds,{animate:false,padding:[120,120]})", bounds)
    for button, (w, s, e, n) in zip(("starting", "destination"), boxes, strict=True):
        page.get_by_role("button", name=f"Select {button} area on map").click()
        for i, point in enumerate(((w, s), (e, n))):
            page.evaluate("([lng,lat]) => testMap.fire('click',{latlng:{lat,lng}})", point)
            page.get_by_text("Click the opposite corner.", exact=True).wait_for(
                state="hidden" if i else "visible"
            )
    page.wait_for_function("""() => document.querySelectorAll('.leaflet-tile-loaded').length > 0 &&
      [...document.querySelectorAll('.leaflet-tile')].every(t => t.complete && t.naturalWidth)""")


def search_pages(ctx, city, repeat, dates):
    """Keep NF1 comparison pairs together; rotate date-query order across rounds."""
    url = f"http://127.0.0.1:{PORT}"
    if dates:
        for area, ranges in DATE_CASES[city].items():
            for start, end, expected in ranges[repeat % 3 :] + ranges[: repeat % 3]:
                page = ctx.new_page()
                page.goto(url)
                select_areas(page, CASES[city][area])
                page.get_by_label("From date", exact=True).fill(start)
                page.get_by_label("To date", exact=True).fill(end)
                yield page, start, end, expected, [], area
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


def visible_route_count(routes):
    """Match the current UI's minimum distinct-trajectory filter across compared searches."""
    minimum = min(5, max((route["count"] for route in routes), default=1))
    return sum(route["count"] >= minimum and len(route["points"]) >= 2 for route in routes)


def latency(out, dates=False):
    """Verify requests, traversal counts and visible paths after each stopped clock."""
    from playwright.sync_api import sync_playwright

    rows = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1920, "height": 1080})
        ctx.set_default_timeout(120_000)
        ctx.add_init_script("""Object.defineProperty(window,'L',{configurable:true,set(L){
          Object.defineProperty(window,'L',{value:L,writable:true,configurable:true});
          L.Map.addInitHook(function(){window.testMap=this});
        }})""")
        for repeat in range(6):
            for city in CASES:
                for page, start, end, count, combined, area in search_pages(ctx, city, repeat, dates):
                    offset = (out / "api.log").stat().st_size
                    page.evaluate(ARM_CLICK)
                    with page.expect_response(lambda r: "/api/subtrajectories/get?" in r.url) as reply:
                        page.get_by_role("button", name="Find routes").click()
                    response = reply.value
                    if not response.ok:
                        raise RuntimeError(f"HTTP {response.status}: {response.url}")
                    params = parse_qs(urlsplit(response.url).query)
                    expected: dict[str, str | float] = {"epsilon": "100"}
                    if dates:
                        expected.update(start_date=start, end_date=end)
                    else:
                        expected.update(start_time=start + ":00", end_time=end + ":00")
                    for prefix, box in zip(("a_", "b_"), CASES[city][area], strict=True):
                        w, s, e, n = box
                        expected.update(
                            {
                                prefix + "longitude": w,
                                prefix + "latitude": s,
                                prefix + "max_longitude": e,
                                prefix + "max_latitude": n,
                            }
                        )
                    if params.keys() != expected.keys():
                        raise ValueError(f"Unexpected query: {params}")
                    for key, value in expected.items():
                        (actual_text,) = params[key]
                        actual: str | float = actual_text
                        if isinstance(value, float):
                            actual = float(actual)
                        # HTML time inputs can serialize HH:MM or HH:MM:SS.
                        if key.endswith("_time"):
                            actual = actual_text if len(actual_text) == 8 else actual_text + ":00"
                        if actual != value:
                            raise ValueError(f"Unexpected {key}: {actual}, expected {value}")
                    page.wait_for_function("() => window.paint")
                    click, ready, labels = page.evaluate("window.paint")
                    download = page.evaluate(
                        "u => performance.getEntriesByName(u).at(-1).responseEnd", response.url
                    )
                    routes = response.json()
                    combined.extend(routes)
                    members = sum(len(r["members"]) for r in routes)
                    visible = visible_route_count(combined)
                    if members != count or labels != visible or not click <= download <= ready:
                        raise ValueError(f"{city} {start}: unexpected workload or map update")
                    with (out / "api.log").open("rb") as stream:
                        stream.seek(offset)
                        block = stream.read().decode()
                    row: dict[str, Any] = dict(
                        city=city,
                        area=area,
                        start=start,
                        end=end,
                        repeat=repeat,
                        click_map_s=(ready - click) / 1000,
                        after_download_s=(ready - download) / 1000,
                        traversals=members,
                        routes=len(routes),
                        visible_paths=labels,
                        json_bytes=len(response.body()),
                        browser=browser.version,
                    )
                    for key, pattern in {
                        "extract_s": r"Stream SQL rows and build subtrajectories took ([\d.]+)",
                        "cluster_s": r"Clustering total took ([\d.]+)",
                        "api_s": r"Find routes request took ([\d.]+)",
                        "input_points": r"including boundaries\): total=([\d,]+)",
                        "distinct_trips": r"SQL results: rows=\d+, distinct trajectories=(\d+)",
                    }.items():
                        (value,) = re.findall(pattern, block)
                        row[key] = float(value) if key.endswith("_s") else int(value.replace(",", ""))
                    save(out / ("date-scaling.csv" if dates else "nf1.csv"), row)
                    rows.append(row)
                    print(f"{city} {start}–{end}, round {repeat}: {row['click_map_s']:.3f}s", flush=True)
        browser.close()
    return rows


def run(dates=False):
    """Run against the full dataset, automatically starting the current production API."""
    check_dataset()
    out = new_run("dates" if dates else "nf1")
    logging.basicConfig(filename=out / "runner.log", level=logging.INFO)
    with api_server(out):
        rows = latency(out, dates)
    lines = []
    for city, area, start, end in dict.fromkeys((r["city"], r["area"], r["start"], r["end"]) for r in rows):
        group = [r for r in rows if (r["city"], r["area"], r["start"], r["end"]) == (city, area, start, end)]
        measured = [r["click_map_s"] for r in group if r["repeat"]]
        lines.append(
            f"{city} {area} {start}–{end}: median={median(measured):.3f}s "
            f"max(including first)={max(r['click_map_s'] for r in group):.3f}s"
        )
    if not dates:
        lines.append("NF1: " + ("PASS" if all(r["click_map_s"] <= 10 for r in rows) else "FAIL"))
    summary(out, lines)


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    run()
