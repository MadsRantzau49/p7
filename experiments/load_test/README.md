# Simultaneous-search load test (2026-12-06)

`load_test.py` runs on the UCloud VM from `~/p7-map` (`.venv/bin/python load_test.py`, `quick` for a smoke test).
It starts the same single-process server as `benchmark.py` (`_serve`, port 8519), sends one untimed warm-up,
then fires N identical NF1 afternoon searches (small areas, 15:00-19:00, all dates, 100 m) at the same moment,
N = 1, 2, 4, 8 (5, 5, 5, 3 rounds). Time = send to last byte of the response (no browser).
Every response is checked against 330 (Porto) / 2,742 (Beijing) traversals.

Run `load-20261206T091507Z` (results/): load.csv (one row per request), api.log (stage times), summary.txt.

| City | N | Requests | Failed | Median (s) | Max (s) | Extract median (s) | Cluster median (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Porto | 1 | 5 | 0 | 0.92 | 0.93 | 0.85 | 0.06 |
| Porto | 2 | 10 | 0 | 1.01 | 1.04 | 0.85 | 0.12 |
| Porto | 4 | 20 | 0 | 1.40 | 1.44 | 0.96 | 0.42 |
| Porto | 8 | 24 | 0 | 1.83 | 3.05 | 1.05 | 0.41 |
| Beijing | 1 | 5 | 0 | 7.72 | 7.77 | 6.94 | 0.70 |
| Beijing | 2 | 10 | 0 | 8.94 | 9.02 | 7.04 | 1.85 |
| Beijing | 4 | 20 | 0 | 13.22 | 13.61 | 8.12 | 5.18 |
| Beijing | 8 | 24 | 9 | 16.94 | 17.51 | 10.90 | 6.20 |

Failures: HTTP 500 after 5.0 s, `psycopg_pool.PoolTimeout` (pool max_size=5, timeout=5 in
backend/src/database/connection.py). Medians/max are over successful requests. Stage medians come from
api.log in request order (failed requests log no stages). Clustering grows most because all requests share one
Python process.
