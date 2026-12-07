# Route-difference experiment

## Goal

The problem statement says the system should show where the routes between two areas differ.
This experiment checks that claim against a human judgement.

A person labels a random sample of Porto traversals by the bridge they use to cross the Douro.
The labelling is blind: the person never sees the system's clusters.
Then `score.py` asks two questions for each distance tolerance (ε = 50, 100, 200 and 1000 m):

- **Precision**: when the system puts two traversals in the same cluster, how often did the person give them the same bridge?
  Low precision means the system merges routes that a person sees as different.
- **Recall**: when the person gave two traversals the same bridge, how often did the system put them in the same cluster?
  Low recall means the system splits one route into several clusters.

The bridge labels are reference labels, not ground truth. They only capture the coarsest route difference
(which bridge), so they test whether the clusters respect that difference, not every possible one.

## The labelling rule

Look only at where the blue line crosses the river. Choose:

| Key | Label | When |
|---|---|---|
| 1 | Arrabida | crosses on the westernmost bridge (near the river mouth) |
| 2 | Infante | crosses on Ponte Infante D. Henrique (east of Luis I) |
| 3 | Luis I | crosses on Ponte Luis I (the iron arch bridge by Ribeira) |
| 4 | Freixo | crosses on the easternmost bridge |
| 5 | No crossing | the line never crosses the river |
| 6 | Other | crosses somewhere else |
| 7 | Unclear | you cannot tell, for example because the GPS points jump across the river |

Ignore everything else: which streets the line uses, where it starts in the green box and where it ends in the red box.
When in doubt, choose Unclear. Unclear traversals are left out of the score.

## How to run

All commands run from the repository root.

1. Export the sample (needs the database tunnel on localhost:15432). Already done, so only rerun this to regenerate:

   ```bash
   venv/bin/python experiments/route_labelling/export_sample.py
   ```

   The sample is fixed by the seed, so a rerun gives the same 100 traversals (50 small boxes, 50 large boxes).
   An existing `output/labels.csv` is never overwritten.

2. Open `experiments/route_labelling/output/labelling.html` in a browser and label all 100 traversals.
   Labels are kept in the browser between visits. When done, click **Download labels.csv**.
   Do not open `output/hidden_clusters.json` before you are finished, it holds the clusters.

3. Score the labels (pass the path of the downloaded file, or move it to `output/labels.csv` first):

   ```bash
   venv/bin/python experiments/route_labelling/score.py ~/Downloads/labels.csv
   ```

   The result is printed and written to `output/results.md`.

## Files

| File | Content |
|---|---|
| `export_sample.py` | extracts and clusters both area pairs exactly as the backend does, samples 50 traversals per pair |
| `labelling_template.html` | the labelling page, `export_sample.py` fills in the data |
| `score.py` | pairwise precision and recall per area pair and ε, and how many clusters each bridge is split into |
| `output/summary.txt` | cluster counts per ε (the small pair matches Table 7.8) and the length of the interpolated end pieces |
| `output/sample.json` | the sampled traversals |
| `output/hidden_clusters.json` | each sampled traversal's cluster and cluster size per ε |
| `output/labels.csv` | the labels (`id,areas,bridge,note`) |

## Setup

- Areas: the small and large box pairs from Table 7.1, departure from A between 10:00 and 14:00, all dates.
- Small pair: 323 traversals, 121 / 73 / 63 / 31 clusters at ε 50 / 100 / 200 / 1000 m (same as Table 7.8).
- Large pair: 7,725 traversals, 1,043 / 697 / 498 / 79 clusters.
- Interpolated piece from the last GPS point to the computed crossing of the box edge: median about 100 m, p90 about 275 m.
  This is the same size as ε, which is why one road can be split into several clusters (the endpoint effect).
