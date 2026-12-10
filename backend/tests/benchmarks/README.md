# Performance and scalability

Run these **from this directory**, with your Python environment active:

```bash
cd /home/madsr/uni/p7/backend/tests/benchmarks
python setup_benchmarks.py
```

One-time prerequisites: Python 3.12+, Node/npm, and the full imported database.
Setup installs the Python dependencies, Chromium (including Linux libraries; may
ask for sudo) and builds the **current** frontend with `/api/` as its API URL.
On WSL, `python setup_benchmarks.py --no-browser` is enough if only controlling
the CPU/two-server experiments. Use the same checkout and dependency versions on
both hosts; the CPU controllers reject different backend source.

## Run a test

| Command | Measures |
|---|---|
| `python performance.py` | NF1: four predefined queries, six click-to-map measurements each |
| `python scalability.py` | NF2: 1,024 / 2,048 / 4,096 / 8,192 real traversals; warm-up + five repetitions |
| `python date_ranges.py` | Twelve increasing-date-range queries; warm-up + five repetitions |
| `python database_performance.py` | PostgreSQL query execution and candidate counts, separately from the browser |
| `python concurrent_users.py` | 1 / 2 / 4 / 8 / 16 users, plus configured process/server splits; five rotated rounds |
| `python cpu_scaling.py` | One WSL backend, 1 / 2 / 4 cores, fixed four workers and 3 GiB; six rounds |
| `python combined_scaling.py` | 1 / 4 WSL cores × one / two servers, 16 users; four balanced rounds |
| `python test_scale.py` | Local CSV/synthetic clustering timings; no database needed |

`performance.py` and `date_ranges.py` start/stop their own single-worker API on
port 18518. `scalability.py` and `database_performance.py` access the database
directly. These four read the **repository root `.env`**; no `PYTHONPATH`, archived
scripts or AI session is needed. The first three browser/database experiments are
best run on UCloud for comparison with the report. Never run two experiments at once.

Database: UCloud `.env` uses `127.0.0.1:5432`; WSL uses `127.0.0.1:15432` through
SSH. Credentials come from `.env`, as in the [Docker guide](../../../docker/README.md).
Use **`DATABASE_NAME=p7`**: these runners follow `main`'s current
`trajectories` / `datasets` / `cities` schema, not the legacy `p7_old` database.
Leave `DATABASE_NAME = ""` in `benchmark_config.py` to use `.env`; an optional
override there affects benchmark processes only.
The direct database runners refuse partial data: expect **2,012,328 Porto** and
**349,252 Beijing** trajectories. Do not initialize/import/drop tables on the
shared database to run benchmarks.

## WSL + UCloud: short setup

Use the **same current checkout** on both machines. Chromium stays on UCloud.
Replace `PORT` below with the SSH port on the UCloud job page.

1. **UCloud:** activate your Python environment, run setup once, then leave this running:

   ```bash
   cd /work/P7/p7/backend/tests/benchmarks
   python serve.py --all
   ```

   This serves the current app on 18621 (one worker), 18622 (another one-worker
   process) and 18630 (four workers, CPUs 0 and 1). The database must already be
   running on the mounted project drive; see the Docker guide. Ctrl-C stops these
   benchmark servers, not the database.

2. **WSL, a separate terminal:** leave this tunnel open:

   ```bash
   ssh -NT -o ExitOnForwardFailure=yes -p PORT \
     -L 127.0.0.1:15432:127.0.0.1:5432 \
     -R 127.0.0.1:18624:127.0.0.1:18624 ucloud@ssh.cloud.sdu.dk
   ```

   If your database tunnel already uses 15432, omit the `-L` line only.

3. **Concurrent placement:** on WSL run `python serve.py --port 18624` and leave it
   open. On **UCloud**, edit `benchmark_config.py` to set:

   ```python
   SECOND_URL = "http://127.0.0.1:18622"
   WSL_URL = "http://127.0.0.1:18624"
   ```

   Then run `python concurrent_users.py` on UCloud. This produces all **710**
   searches, using one shared 16-user baseline for both placement comparisons.
   Leave these two settings empty to test only the primary server.
   Stop the WSL `serve.py` with Ctrl-C when finished.

4. **CPU and combined scaling:** on **WSL**, set `SSH_PORT`, `REMOTE_REPO` and
   `REMOTE_PYTHON` in `benchmark_config.py` to the actual UCloud checkout and Python executable
   (use `which python` in the active UCloud environment). Then:

   ```bash
   python cpu_scaling.py
   python combined_scaling.py
   ```

   Each command builds/starts/stops its **own** WSL Docker API; do not keep the
   manual WSL `serve.py` on port 18624 running. Use a local Linux Docker daemon,
   host networking, visible cgroup v2 and CPUs 0–3. Expect **612** and **512** timed
   searches respectively. The UCloud browser is started through SSH, so key-based
   `ssh -p PORT ucloud@ssh.cloud.sdu.dk` must work without a password prompt.
   Match `DOCKER_PYTHON_IMAGE` to UCloud's Python (default `python:3.12-slim`).
   Actual controller, container and remote-browser versions are saved with the results.

Close the tunnel and UCloud `serve.py --all` after testing. No benchmark stops the
shared database. `python serve.py` alone is enough for primary-server concurrency;
the other two endpoints are only needed for placement/combined experiments.

## Results and checks

Every measurement runner creates a **new** `runs/<time>-<test>-<id>/` directory
here, prints its path and saves raw CSV/JSONL, versions and `summary.txt`.
API-owning runners also save `api.log`. Interrupted runs keep completed rows;
rerun the command to get a new directory. No report tables are edited automatically.
Keep results from both hosts before ending the UCloud job.

- NF1 checks all 24 clicks against 10 s; median excludes the first measurement,
  maximum includes it. NF2 excludes warm-up and requires each doubling ratio < 4.
- Concurrent queries: Porto large areas, 1–10 July 2013 (**1,055** traversals);
  Beijing small areas, 7 February 2008 (**1,191**); 100 m, no time-of-day filter.
  Every response is checked after its map clock stops.
- Burst rate = users / seconds from **first click to last map update**, then median
  across rounds. It is not sustained throughput or users / median user wait.
- A second API process on UCloud is not a second server. WSL + UCloud still share
  one database; adding API cores does not add database cores.
- `python cpu_scaling.py --plan` and `python combined_scaling.py --plan` print
  the designs without starting servers or submitting searches. All runners accept
  `--help`. Optional huge CSV tests: `python test_scale.py -m extra_test`; RAM/disk
  guards may skip them.
- If setup/maps fail, check the database tunnel, free benchmark ports, Chromium
  dependencies and basemap internet access. Check `api.log` / `browser.log` before
  retrying. Do not compare a WSL browser run with a UCloud browser baseline.

`datasets.py`, `prepare.py`, `workloads.py`, `benchmark_config.py` and the underscore-prefixed
files are shared helpers, not separate experiments. `test_datasets.py` checks
fixture correctness; `route_quality.py` is a different experiment and is unchanged.
