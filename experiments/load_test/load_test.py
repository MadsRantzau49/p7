"""Concurrent-search load test for the P7 API, run on the UCloud VM from ~/p7-map.

Starts the same single-process server as benchmark.py, then sends N identical NF1 searches
(afternoon window, small areas, all dates, 100 m) at the same moment, for N = 1, 2, 4, 8.
Each request is timed from send to the last byte of the response, so the browser is excluded.
Every successful response is checked against the traversal count of the report.

Usage on the VM:  .venv/bin/python load_test.py
Results:          runs/load-<UTC timestamp>/load.csv, api.log, summary.txt
"""
import csv
import json
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from math import ceil
from pathlib import Path
from statistics import median
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from benchmark import CASES  # noqa: E402  (same boxes as the NF1 benchmark)

PORT = 8519
LEVELS = {1: 5, 2: 5, 4: 5, 8: 3}  # concurrent searches -> rounds
CITIES = ("Porto", "Beijing")
if sys.argv[1:] == ["quick"]:  # smoke test: Porto only, one round of 1 and 2
    LEVELS, CITIES = {1: 1, 2: 1}, ("Porto",)
WINDOW = ("15:00", "19:00")
FIELDS = ["city", "concurrency", "round", "slot", "start_offset_s", "seconds", "status",
          "traversals", "ok", "error"]


def search_url(city):
    (a, b) = CASES[city]["narrow"]
    query = dict(a_longitude=a[0], a_latitude=a[1], a_max_longitude=a[2], a_max_latitude=a[3],
                 b_longitude=b[0], b_latitude=b[1], b_max_longitude=b[2], b_max_latitude=b[3],
                 epsilon=100, start_time=WINDOW[0], end_time=WINDOW[1])
    return f"http://127.0.0.1:{PORT}/api/subtrajectories/get?{urlencode(query)}"


def one_request(url, expected):
    """Return (seconds, status, traversals, ok, error) for one search."""
    start = time.perf_counter()
    try:
        with urlopen(url, timeout=600) as response:
            body = response.read()
            status = response.status
    except HTTPError as error:
        return time.perf_counter() - start, error.code, 0, False, error.read()[:200].decode(errors="replace")
    except Exception as error:  # timeouts, refused connections
        return time.perf_counter() - start, 0, 0, False, repr(error)[:200]
    seconds = time.perf_counter() - start
    traversals = sum(len(route["members"]) for route in json.loads(body))
    ok = traversals == expected
    return seconds, status, traversals, ok, "" if ok else f"expected {expected} traversals"


def burst(url, expected, n):
    """Send n requests released at the same moment and return their results in slot order."""
    results = [None] * n
    gate = threading.Barrier(n + 1)
    t0 = [0.0]

    def worker(slot):
        gate.wait()
        offset = time.perf_counter() - t0[0]
        results[slot] = (offset, *one_request(url, expected))

    threads = [threading.Thread(target=worker, args=(slot,)) for slot in range(n)]
    for thread in threads:
        thread.start()
    t0[0] = time.perf_counter()
    gate.wait()
    for thread in threads:
        thread.join()
    return results


def percentile(values, share):
    ordered = sorted(values)
    return ordered[max(ceil(share * len(ordered)) - 1, 0)]


def main():
    out = ROOT / "runs" / datetime.now(timezone.utc).strftime("load-%Y%m%dT%H%M%SZ")
    out.mkdir(parents=True)
    print(f"Results: {out}", flush=True)
    rows = []
    with (out / "api.log").open("w") as log, (out / "load.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        server = subprocess.Popen([sys.executable, str(ROOT / "benchmark.py"), "_serve", str(PORT)],
                                  stdout=log, stderr=log)
        try:
            for _ in range(60):
                if server.poll() is not None:
                    raise RuntimeError(f"Server failed; see {out}/api.log")
                try:
                    with urlopen(f"http://127.0.0.1:{PORT}/api/subtrajectories/health", timeout=2):
                        break
                except OSError:
                    time.sleep(1)
            else:
                raise RuntimeError("API did not become healthy")

            for city in CITIES:
                url, expected = search_url(city), CASES[city]["expected"][1]
                warm = one_request(url, expected)  # untimed warm-up, like the cached NF1 runs
                print(f"{city} warm-up: {warm[0]:.2f} s, ok={warm[3]}", flush=True)
                for n, rounds in LEVELS.items():
                    for round_no in range(1, rounds + 1):
                        for slot, result in enumerate(burst(url, expected, n)):
                            offset, seconds, status, traversals, ok, error = result
                            row = dict(city=city, concurrency=n, round=round_no, slot=slot,
                                       start_offset_s=round(offset, 4), seconds=round(seconds, 3),
                                       status=status, traversals=traversals, ok=ok, error=error)
                            writer.writerow(row)
                            rows.append(row)
                        handle.flush()
                        done = [r for r in rows if r["city"] == city and r["concurrency"] == n
                                and r["round"] == round_no]
                        print(f"{city} N={n} round {round_no}: "
                              + ", ".join(f"{r['seconds']:.2f}{'' if r['ok'] else '!'}" for r in done),
                              flush=True)
                        time.sleep(2)
        finally:
            server.terminate()
            server.wait(timeout=30)

    lines = ["city  N  requests  failed  median_s  p95_s  max_s  share<=10s"]
    for city in CITIES:
        for n in LEVELS:
            group = [r for r in rows if r["city"] == city and r["concurrency"] == n]
            good = [r["seconds"] for r in group if r["ok"]]
            failed = len(group) - len(good)
            if good:
                within = sum(s <= 10 for s in good) / len(group)
                lines.append(f"{city} {n} {len(group)} {failed} {median(good):.2f} "
                             f"{percentile(good, 0.95):.2f} {max(good):.2f} {within:.0%}")
            else:
                lines.append(f"{city} {n} {len(group)} {failed} - - - 0%")
    summary = "\n".join(lines)
    (out / "summary.txt").write_text(summary + "\n")
    print(summary)


if __name__ == "__main__":
    main()
