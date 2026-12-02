# View the map and repeat the report benchmarks on UCloud

The `p7` job is a Linux server. It serves the map and API on one port. You can open the map in your laptop browser, or ask `benchmark.py` to open it in Chromium **on the VM** and measure the four predefined searches. Only the latter produces the report timings.

## Open the map

On your **laptop** (Bash or WSL), open the running `p7` job in UCloud and copy its SSH port. Enter that number at the prompt:

```bash
read -rp 'SSH port on the p7 job: ' PORT
ssh -t -o ExitOnForwardFailure=yes -L 127.0.0.1:8517:127.0.0.1:8517 -p "$PORT" ucloud@ssh.cloud.sdu.dk \
  'cd ~/p7-map && .venv/bin/python benchmark.py view'
```

Once it says `Uvicorn running`, open **http://127.0.0.1:8517** on your laptop. Select a starting area and a destination by clicking two opposite corners for each, then click **Find routes**. Leave the terminal open; **Ctrl+C** closes the viewer. If `~/p7-map` does not exist on this VM, do the setup below first.

## One-time setup (or deploy a new revision)

1. **On your laptop**, in the repository root, build the normal frontend and copy it, the backend and the one benchmark script to your VM directory. Use Node 22.12+ or 24, npm, and an SSH key registered with UCloud. Set `PORT` as above in this terminal.

   ```bash
   (cd frontend && npm ci && VITE_BACKEND_API_PATH=/api/ npm run build) &&
   tar --exclude=__pycache__ -cf - benchmark.py frontend/dist backend/src backend/requirements.txt |
     ssh -p "$PORT" ucloud@ssh.cloud.sdu.dk 'mkdir -p ~/p7-map && cd ~/p7-map && tar xf -'
   ```

2. **Connect to the VM** with `ssh -p "$PORT" ucloud@ssh.cloud.sdu.dk`. Check that the project drive and populated database are available:

   ```bash
   findmnt -T /work/P7
   docker ps --format '{{.Names}}'
   ```

   The drive source should be `ucloud-…` and the container `trajectory-database-postgres-1`. If the job restarted and the database is stopped, first confirm the mount, then run `(cd /work/P7/p7 && docker compose -f docker/database.compose.yml up -d)`. Use the existing database; no import is needed.

3. **On the VM**, install the backend in its own directory:

   ```bash
   cd ~/p7-map
   ln -sfn /work/P7/p7/.env .env
   python3 -m venv .venv
   .venv/bin/pip install -r backend/requirements.txt
   ```

   This is enough for the viewer. **For benchmarking**, also install the browser and its runtime libraries. On the Ubuntu 26.04 `p7` VM:

   ```bash
   .venv/bin/pip install playwright==1.65.3
   sudo apt-get update
   sudo apt-get install -y fontconfig fonts-dejavu-core libatk1.0-0t64 libatk-bridge2.0-0t64 \
     libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libgbm1 libasound2t64 libatspi2.0-0t64 \
     libxrender1 libxi6 libxres1
   .venv/bin/playwright install chromium --only-shell
   ```

   Type `exit` to return to the laptop. For later code changes repeat step 1; dependency installation is only needed when the environment changes.

## Run the benchmark and get the numbers

From your **laptop**, with the VM otherwise idle, run:

```bash
ssh -p "$PORT" ucloud@ssh.cloud.sdu.dk 'cd ~/p7-map && .venv/bin/python benchmark.py run'
```

The script starts its own server, clicks the real **Find routes** button in Chromium, prints each click time, then runs the clustering experiment and prints the NF1 and NF2 verdicts. It also measures how the full search scales over longer date ranges. To run **only the date-range experiment**, use the command below (after deploying the latest `benchmark.py`):

```bash
ssh -p "$PORT" ucloud@ssh.cloud.sdu.dk 'cd ~/p7-map && .venv/bin/python benchmark.py dates'
```

You do not need to start the viewer or draw the areas yourself. Copy the results back using the timestamp printed at the start, for example:

```bash
read -rp 'Result timestamp printed by the benchmark: ' RUN
mkdir -p runs
scp -r -P "$PORT" "ucloud@ssh.cloud.sdu.dk:p7-map/runs/$RUN" runs/
```

| Output in `runs/<timestamp>/` | What it tells you |
|---|---|
| `summary.txt` | Results for the selected experiment(s), including the date-range table with median click-to-map and stage times. Written only after a complete run. |
| `nf1.csv` | One row per click: end-to-end time, retrieval/extraction, clustering, total API time, download-end to map-visible time, traversals, distinct trips, input points, routes, visible paths and response bytes. |
| `date-scaling.csv` | All 36 date-range clicks. `start` and `end` are inclusive local dates; the timing and workload columns match `nf1.csv`. |
| PNGs | The actual Porto and Beijing maps after the first observation of each query. |
| `nf2.csv` | One row per clustering call: city, input size, point total, median point count, output clusters and wall-clock seconds. |
| `volume.csv` | Full dataset and spatial candidate counts, measured after timing. Candidate points are stored points on trips passing both box predicates, not physical disk reads. |
| `api.log`, `clustering.log` | Detailed stages, including projection, grid construction and matching. |

**NF1.** The exact start and end boxes are in `CASES` in `benchmark.py`. Each city uses the same narrow corridor at 10:00–14:00 and 15:00–19:00 local time, all dates and a tolerance of 100 m. The second search uses **Compare**. The browser clock runs from the click to a frame after the new route paths and count labels are present, the busy overlay is gone and the tiles have loaded. The script checks the number of paths against the filtered response and the traversal count against the report. It retains the first observation and five repetitions; all six must be at most 10 s for each query. `after_download_s` includes response handling, React, Leaflet and the wait for paint; `api_s` already includes extraction and clustering.

**NF2.** Each city's broad corridor is extracted once. The script draws nested samples of 1,024, 2,048, 4,096 and 8,192 traversals, preserving their point-count distribution and extraction order. It times the complete clustering call at 100 m, excludes one warm-up per size, and calculates `median(2n) / median(n)` from five repetitions. Every ratio must be strictly below four.

**Longer date ranges.** `DATE_CASES` contains three nested ranges per city, selected using an untimed count of departures per day. Porto uses the broad corridor and Beijing the narrow corridor. Each search begins on a fresh page with the same viewport, default route filter, 100 m tolerance and no daily hour restriction. Only the dates change within each city. The order of the three ranges rotates between rounds. The CSV retains all six observations per range; the summary gives the actual traversal and point counts and the medians of the last five. The results describe end-to-end growth without imposing a pass/fail threshold.

**Troubleshooting:** An SSH timeout usually means the job stopped or its port changed. An error binding local port 8517 means another viewer is open. If the UI is disconnected, check the database and `.env` on the VM. A benchmark timeout or workload mismatch is an incomplete run: keep its logs and rerun into a new directory. A completed search over 10 s is a valid measurement and counts as a miss.
