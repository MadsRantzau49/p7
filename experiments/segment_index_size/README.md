# Size of a segment-level GiST index (2026-12-05)

Question: how large would the index be if every segment (pair of consecutive points) had its own box,
instead of one box per trajectory as in `idx_trips_trip`?

Method
1. `python3 -I make_segments.py <repo>/data <outdir>` writes one MobilityDB `stbox` per segment for a
   random 2 % of Porto trips (1,619,848 segments) and 3 % of Beijing taxis split like `helpers/parsers.py`
   (536,456 segments).
2. Loaded into the project's exact DB image (`mobilitydb/mobilitydb@sha256:8409e389...`, PostgreSQL 18.4,
   MobilityDB 1.3.0, PostGIS 3.6.4) as tables `(traj_id int, box stbox)`, `CREATE INDEX ... USING gist(box)`,
   `VACUUM ANALYZE`, then `pg_relation_size`.
3. Bytes per entry multiplied by the stored segment counts (points stored - trajectories stored, Table 7.3/7.4).

Measured: 206.6 B per index entry (Porto and Beijing alike; stbox = 80 B, GiST pages about half full,
no sorted build for stbox), 117.2 B per table row. The one-box-per-trajectory index measured 204-205 B per entry.

| | Entries | Index | Box table |
|---|---:|---:|---:|
| Segments, Porto | 80,007,542 | 16.5 GB | |
| Segments, Beijing | 14,004,288 | 2.9 GB | |
| Segments, total | 94,011,830 | 19.4 GB (18.1 GiB) | 11.0 GB |
| Whole trajectories (current) | 2,361,580 | about 0.48 GB | |
| 10 boxes per trajectory (estimate) | 23,615,800 | about 4.9 GB | 2.8 GB |

The segment index alone exceeds the VM's 10.9 GiB RAM and the database container's 7 GB limit.
It has about 40 times as many entries as the whole-trajectory index.
