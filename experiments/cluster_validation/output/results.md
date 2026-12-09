# Cluster validation results

Pair precision: share of pairs in the same cluster whose matched roads overlap at least the threshold (1 = no merges).
Pair recall: share of pairs whose roads overlap at least the threshold that are in the same cluster (1 = no splits).
Top-5 counts: (count shown, trajectories that drove the representative's roads, of those counted in the cluster).

## porto_10_14 (323 traversals, 52003 pairs)

- Pairs whose roads overlap ≥ 0.8: 10614 (20.4%)
- Pairs whose roads overlap ≥ 0.9: 741 (1.4%)

| ε (m) | order | overlap | clusters | pair precision | pair recall | top-5 counts |
|---|---|---|---|---|---|---|
| 25 | popularity | 0.8 | 312 | 1.000 | 0.001 | 2/108/2, 2/100/2, 2/102/2, 2/106/2, 2/99/2 |
| 25 | popularity | 0.9 | 312 | 0.545 | 0.008 | 2/4/1, 2/1/1, 2/3/2, 2/10/2, 2/8/1 |
| 25 | database | 0.8 | 311 | 1.000 | 0.001 | 3/95/3, 2/101/2, 2/92/2, 2/109/2, 2/109/2 |
| 25 | database | 0.9 | 311 | 0.615 | 0.011 | 3/13/3, 2/5/1, 2/11/2, 2/3/1, 2/5/2 |
| 50 | popularity | 0.8 | 125 | 0.950 | 0.244 | 52/95/50, 46/113/46, 14/101/14, 13/95/13, 9/87/8 |
| 50 | popularity | 0.9 | 125 | 0.087 | 0.320 | 52/16/10, 46/3/3, 14/8/2, 13/2/1, 9/6/2 |
| 50 | database | 0.8 | 125 | 0.948 | 0.204 | 52/75/40, 30/113/30, 16/105/16, 15/107/15, 13/95/13 |
| 50 | database | 0.9 | 125 | 0.092 | 0.282 | 52/1/1, 30/16/5, 16/8/3, 15/2/1, 13/9/5 |
| 100 | popularity | 0.8 | 73 | 0.936 | 0.856 | 99/106/91, 95/95/93, 24/18/16, 11/98/11, 9/16/9 |
| 100 | popularity | 0.9 | 73 | 0.074 | 0.965 | 99/11/11, 95/16/16, 24/5/5, 11/1/1, 9/4/4 |
| 100 | database | 0.8 | 72 | 0.929 | 0.935 | 109/113/108, 95/75/74, 24/21/19, 9/14/9, 5/1/1 |
| 100 | database | 0.9 | 72 | 0.069 | 0.993 | 109/16/16, 95/1/1, 24/4/4, 9/6/6, 5/1/1 |
| 200 | popularity | 0.8 | 63 | 0.903 | 0.989 | 116/86/86, 96/95/95, 26/18/18, 9/14/9, 6/14/6 |
| 200 | popularity | 0.9 | 63 | 0.064 | 1.000 | 116/1/1, 96/6/6, 26/5/5, 9/6/6, 6/2/2 |
| 200 | database | 0.8 | 62 | 0.903 | 0.989 | 116/113/113, 96/75/75, 26/21/21, 9/14/9, 6/14/6 |
| 200 | database | 0.9 | 62 | 0.064 | 1.000 | 116/16/16, 96/1/1, 26/4/4, 9/6/6, 6/2/2 |

Agreement between popularity and database order (Adjusted Rand Index, 1 = identical):

- ε = 25 m: 0.917
- ε = 50 m: 0.443
- ε = 100 m: 0.938
- ε = 200 m: 1.000

Start-point grid and checks vs trying every representative:

- ε = 25 m: identical clusters: True, 0.023 s vs 0.040 s
- ε = 50 m: identical clusters: True, 0.016 s vs 0.020 s
- ε = 100 m: identical clusters: True, 0.020 s vs 0.021 s
- ε = 200 m: identical clusters: True, 0.021 s vs 0.028 s

## porto_15_19 (330 traversals, 54285 pairs)

- Pairs whose roads overlap ≥ 0.8: 10739 (19.8%)
- Pairs whose roads overlap ≥ 0.9: 575 (1.1%)

| ε (m) | order | overlap | clusters | pair precision | pair recall | top-5 counts |
|---|---|---|---|---|---|---|
| 25 | popularity | 0.8 | 322 | 1.000 | 0.001 | 3/79/3, 3/79/3, 2/122/2, 2/126/2, 2/72/2 |
| 25 | popularity | 0.9 | 322 | 0.600 | 0.010 | 3/3/2, 3/8/2, 2/4/2, 2/4/1, 2/3/2 |
| 25 | database | 0.8 | 324 | 1.000 | 0.001 | 2/103/2, 2/73/2, 2/122/2, 2/79/2, 2/76/2 |
| 25 | database | 0.9 | 324 | 0.667 | 0.007 | 2/1/1, 2/5/2, 2/4/2, 2/3/2, 2/3/2 |
| 50 | popularity | 0.8 | 129 | 0.939 | 0.134 | 33/78/33, 27/113/24, 19/119/19, 14/90/11, 13/121/12 |
| 50 | popularity | 0.9 | 129 | 0.095 | 0.254 | 33/4/3, 27/1/1, 19/1/1, 14/1/1, 13/2/1 |
| 50 | database | 0.8 | 134 | 0.960 | 0.085 | 18/78/18, 17/78/17, 15/103/14, 15/108/14, 13/125/13 |
| 50 | database | 0.9 | 134 | 0.104 | 0.172 | 18/13/7, 17/12/4, 15/1/1, 15/2/1, 13/7/3 |
| 100 | popularity | 0.8 | 75 | 0.907 | 0.907 | 126/118/114, 71/76/69, 23/22/21, 12/15/12, 7/77/6 |
| 100 | popularity | 0.9 | 75 | 0.052 | 0.962 | 126/10/10, 71/10/9, 23/6/6, 12/5/5, 7/3/2 |
| 100 | database | 0.8 | 75 | 0.909 | 0.751 | 109/126/105, 71/78/71, 23/15/14, 18/117/17, 8/15/8 |
| 100 | database | 0.9 | 75 | 0.059 | 0.915 | 109/11/11, 71/13/13, 23/1/1, 18/3/1, 8/5/4 |
| 200 | popularity | 0.8 | 63 | 0.893 | 0.982 | 130/108/108, 78/79/78, 25/20/20, 13/14/13, 5/5/5 |
| 200 | popularity | 0.9 | 63 | 0.049 | 1.000 | 130/2/2, 78/7/7, 25/2/2, 13/4/4, 5/1/1 |
| 200 | database | 0.8 | 63 | 0.893 | 0.982 | 130/126/125, 78/78/77, 25/15/15, 13/14/12, 5/5/5 |
| 200 | database | 0.9 | 63 | 0.049 | 1.000 | 130/11/11, 78/13/13, 25/1/1, 13/2/2, 5/1/1 |

Agreement between popularity and database order (Adjusted Rand Index, 1 = identical):

- ε = 25 m: 0.750
- ε = 50 m: 0.298
- ε = 100 m: 0.870
- ε = 200 m: 1.000

Start-point grid and checks vs trying every representative:

- ε = 25 m: identical clusters: True, 0.023 s vs 0.042 s
- ε = 50 m: identical clusters: True, 0.023 s vs 0.026 s
- ε = 100 m: identical clusters: True, 0.019 s vs 0.022 s
- ε = 200 m: identical clusters: True, 0.029 s vs 0.036 s
