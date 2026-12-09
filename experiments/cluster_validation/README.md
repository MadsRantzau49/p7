# Cluster validation

Do the clusters correspond to the routes that vehicles actually drove? Three properties are tested:

1. **One cluster = one route** (no merges): traversals in the same cluster drove the same roads.
2. **One route = one cluster** (no splits): traversals that drove the same roads are in the same cluster.
3. **The counts are right**: the count shown for a cluster matches the number of trajectories that drove its route.

The answer key comes from **map-matching**. OSRM snaps every traversal onto the OpenStreetMap road network and
returns the road segments it drove. Two traversals drove the same route when their road paths **overlap at
least 80%** (shared length ÷ the longer path). 90% is also reported.

Run on 9 December 2026 against the VM database, after the `db_final` regeneration, with the code on `main` (39796ff).

## How to run

```bash
# 1. Road network for Porto (BBBike extract of OpenStreetMap) and an OSRM server on port 5005
mkdir -p osrm && curl -L -o osrm/porto.osm.pbf https://download.bbbike.org/osm/bbbike/Porto/Porto.osm.pbf
docker run --rm -v "$PWD/osrm:/data" ghcr.io/project-osrm/osrm-backend:v5.27.1 osrm-extract -p /opt/car.lua /data/porto.osm.pbf
docker run --rm -v "$PWD/osrm:/data" ghcr.io/project-osrm/osrm-backend:v5.27.1 osrm-partition /data/porto.osrm
docker run --rm -v "$PWD/osrm:/data" ghcr.io/project-osrm/osrm-backend:v5.27.1 osrm-customize /data/porto.osrm
docker run -d --rm --name osrm -p 127.0.0.1:5005:5000 -v "$PWD/osrm:/data" \
    ghcr.io/project-osrm/osrm-backend:v5.27.1 osrm-routed --algorithm mld --max-matching-size 1000 /data/porto.osrm

# 2. Python: the project's requirements plus numpy, matplotlib and httpx
#    Database through the tunnel: DATABASE_HOST=localhost DATABASE_PORT=15432 DATABASE_NAME=p7 DATABASE_USER=postgres
python export_traversals.py   # output/traversals.json (the system's own extraction query)
python match_traversals.py    # output/matches.json (OSRM /match, about 1 minute)
python analyse.py             # output/results.md and results.json
python plot_clusters.py porto_10_14 && python plot_clusters.py porto_15_19
python plot_clusters.py porto_10_14 100   # one row, ε = 100 m, for the report
python trim_check.py          # output/trim_check.md (diagnosis of the splits)
python grid_check.py          # output/grid_check.md (start-point grid, Porto and Beijing, needs the database)
```

| File | What it does |
|---|---|
| `common.py` | Queries (the two Porto NF1 queries), distance tolerances and overlap thresholds |
| `export_traversals.py` | Extracts the traversals with `SubtrajectoryService` and saves them |
| `match_traversals.py` | Map-matches each traversal with OSRM and keeps the driven road segments |
| `analyse.py` | Clusters with the system's code (both processing orders, ε = 25/50/100/200 m) and scores the result |
| `plot_clusters.py` | Draws the four largest clusters per ε, one panel per cluster |
| `trim_check.py` | Clusters again with 200 or 400 m cut off both ends, to see where the splits come from |
| `grid_check.py` | Checks that the start-point grid doesn't change the clusters, and counts the work it saves |

## Data and answer-key quality

- The two Porto NF1 queries (same areas A and B, departures 10–14 and 15–19, all dates): 323 and 330 traversals.
- **All 653 traversals were map-matched.** The median OSRM confidence was 0.977. 249 and 269 matched as one
  piece without gaps. About 20% had some inner points OSRM couldn't place (a median of 7% of their points).
  OSRM bridged those gaps by routing.
- **Two traversals of the same streets overlap at most about 93%,** because their first and last points and the
  map-matching vary. Only 1.4% and 1.1% of pairs reach 90%, so **90% is too strict for this data** and
  **80% is the threshold used**. About 20% of all pairs reach 80%.
- **A first attempt was rejected.** It grouped traversals into "real routes" first (complete linkage, every pair
  ≥ 80%), and that cut continuous corridors into arbitrary groups: the "different routes" it found inside one
  cluster shared 82–90% of their roads. The pair measures below avoid that step.

## Results (overlap ≥ 0.8)

**Pair precision** is the share of pairs in the same cluster that drove the same roads (1 = no merges).
**Pair recall** is the share of pairs that drove the same roads and are in the same cluster (1 = no splits).

| ε | 10–14: clusters | precision | recall | 15–19: clusters | precision | recall |
|---|---|---|---|---|---|---|
| 25 m | 312 | 1.00 | 0.001 | 322 | 1.00 | 0.001 |
| 50 m | 125 | 0.95 | 0.24 | 129 | 0.94 | 0.13 |
| **100 m** | **73** | **0.94** | **0.86** | **75** | **0.91** | **0.91** |
| 200 m | 63 | 0.90 | 0.99 | 63 | 0.89 | 0.98 |

These rows use popularity order, as the system does. The full tables, including database order and 90%
overlap, are in `output/results.md`.

**Counts at ε = 100 m.** These are the four largest clusters. Each entry gives the count shown, then the
trajectories that drove the representative's roads, then how many of those are counted in the cluster.

- 10–14: 99 / 106 / 91, 95 / 95 / 93, 24 / 18 / 16, 11 / 98 / 11
- 15–19: 126 / 118 / 114, 71 / 76 / 69, 23 / 22 / 21, 12 / 15 / 12

## Findings

1. **Merges are rare (property 1 holds).** With ε = 50–200 m, about 89–95% of the pairs the system puts in one
   cluster drove at least 80% the same roads. Precision falls only slightly as ε grows. A difference that covers
   under 20% of the route, such as one block on a parallel street, isn't counted as a different route by this
   measure.
2. **Splits are the main weakness (property 2).**
   - **At 50 m, splitting is severe.** The main eastern corridor appears as four clusters of 52, 46, 14 and 13
     trajectories that look identical on the map, and recall is only 0.13–0.24. Porto's 15-second sampling
     makes the polylines of the same street differ by more than 50 m. **ε = 25–50 m is too small for this data.**
   - **At 100 m, 9–14% of same-route pairs are still separated.** The drawings and `trim_check.py` show where
     those splits come from:
     - **Some come from where traversals cross the border of an area.** The cluster of 11 at 10–14 follows the
       streets of the cluster of 99 to within about 50 m, but enters B 119 m further along B's edge. The Fréchet
       distance pins the end points together, so the two are kept apart. With 200 m cut off both ends, recall
       rises to 0.93 and 0.95 and precision doesn't change.
     - **Others are real differences in the last few hundred metres.** The two largest eastern clusters in both
       queries share the whole corridor and separate only in the last 380–530 m, up to 690–770 m apart, where
       they enter B by different streets.
3. **Counts per cluster are about right (property 3), but a corridor can be shown as several lines.** For the
   two largest clusters, the count shown is within about 10% of the number of trajectories that drove the
   representative's roads. When a corridor is split, its use is divided between clusters, for example
   99 + 95 + 11 for the eastern corridor at 10–14. An analyst must add these up to compare corridors.
4. **The choice of ε.** 100 m and 200 m are both supported. 200 m gives fewer splits (recall 0.98–0.99) for
   slightly more merges (precision 0.89–0.90 instead of 0.91–0.94). 25–50 m isn't. The data justify 100 m as
   the default, but don't single it out over 200 m.
5. **Popularity order has no consistent benefit.**

   | ε | Precision (popularity vs database) | Recall, 10–14 | Recall, 15–19 | Agreement (Adjusted Rand Index) |
   |---|---|---|---|---|
   | 50 m | about equal | popularity higher | popularity higher | 0.30–0.44 |
   | 100 m | equal | database higher: 0.86 vs 0.94 | popularity higher: 0.91 vs 0.75 | 0.87–0.94 |
   | 200 m | identical | identical | identical | 1.00 |

   The order matters little at the tolerances that work (100–200 m), and where it matters, neither order is
   consistently better.
6. **The start-point grid with the cheap checks never changed the result, and it saves work on large inputs.**
   Identical clusters were produced in all 12 runs: 8 in `analyse.py` and 4 in `grid_check.py`.

   | Query (ε = 100 m) | Full Fréchet checks, with grid | without grid | Assignment time, with grid | without grid |
   |---|---|---|---|---|
   | Porto 10–14 | 403 | 504 | 0.02 s | 0.02 s |
   | Porto 15–19 | 318 | 445 | 0.02 s | 0.02 s |
   | Beijing 10–14 | 1,602 | 10,532 | 0.07 s | 1.06 s |
   | Beijing 15–19 | 2,318 | 18,317 | 0.11 s | 1.74 s |

   Its value is speed on large inputs: about 15× faster assignment on Beijing (timings vary a little between runs), and no difference on Porto.
7. **Beijing barely groups at all.** At 100 m it gives 2,133 clusters for 2,179 traversals and 2,662 for 2,742.
   Beijing wasn't map-matched, because its sparse sampling would make the answer key unreliable.

## Limitations

- Two queries between one pair of areas, in one city.
- Map-matching is an estimate. About 20% of traversals had gaps that OSRM bridged by routing.
- The road network is current OpenStreetMap (December 2026), not the 2013–14 network the taxis drove.
- The overlap threshold defines what counts as "the same route". 80% means a difference covering under 20% of
  the route is treated as the same route.

## Possible improvements (not implemented)

- **Make the comparison tolerant near the borders of A and B.** For example, compare the routes without their
  first and last few hundred metres. The trim check suggests this removes a large share of the splits at
  100 m without adding merges.
- **Group clusters by corridor in the interface,** so their counts can be added.
- **Drop the popularity ordering,** or keep it with the result stated: it didn't help on this data.
