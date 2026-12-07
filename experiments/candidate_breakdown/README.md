# Candidate breakdown

Measurements behind the report's subsection "Candidate trajectories" and the candidates column in the date-range table. Run on 2026-12-04 against the UCloud database (PostgreSQL 18.4, PostGIS 3.6.4, MobilityDB 1.3.0, GiST index on `trips.trip`, 2,012,328 Porto and 349,252 Beijing trajectories).

Both scripts are **read-only**: every query runs in a `READ ONLY` transaction, and nothing is created on the server. They build the search query with the app's own code (`TrajectoryRepository._subtrajectory_statement`), so they measure exactly what the app sends.

## What each script measures

| Script | Searches | Result file |
|---|---|---|
| `test1.py` | The date-range searches from `benchmark.py` on both corridors in both cities, and the four NF1 searches | `results/test1_run.csv` |
| `test_abc.py` | Square areas of 250 m, 500 m, 1 km and 2 km centred on both corridors in both cities. Porto over the whole year, Beijing 5–7 Feb 2008 | `results/test_abc_run.csv` |

For every search they record:

- **Candidates:** trajectories whose bounding box overlaps both areas (the index result).
- **Traversals:** A→B pieces whose local departure date is inside the selected dates. These are checked against the report's counts in `test1.py`.
- **Database time:** `EXPLAIN (ANALYZE, BUFFERS)` of the app's query. Run 1 is kept separately, and the result is the median of runs 2–6. All pages came from cache.

`test_abc.py` also records:

- **The selected-dates window:** the same query with the search window limited to the selected local dates instead of one day before and after. It must give the same traversals.
- **Tighter boxes:** how many candidates would remain with one box per segment (`segments`) or ten boxes per trajectory (`splitNStboxes`). These are computed per query, and no such index is built, so they are counts, not times.

## Running

The scripts connect to `localhost:15432`, an SSH tunnel to the database on the VM. The password comes from `~/.pgpass`. Use the backend's virtual environment:

```bash
python test1.py validate
```

```bash
python test1.py run
```

```bash
python test_abc.py run
```

`validate` runs two searches as a quick check. `run` writes `results/<script>_run.csv` (it appends, so delete the old file first). `test1.py run` takes about 10 minutes and `test_abc.py run` about 30 minutes. Do not run them at the same time as `benchmark.py`.
