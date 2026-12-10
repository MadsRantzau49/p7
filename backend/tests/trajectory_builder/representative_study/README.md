# Representative route study

Measures whether people accept the clustering algorithm's representative route as a proper
representation of its cluster, and whether they accept it as often as the cluster's most central trip.
It only runs the backend's clustering; it changes none of it. Clusters and representatives come from
`ClusteringService.find_routes`, the same call the app's search makes. Each representative is identified by
matching the route the service returns against its cluster's trips, and a search stops with an error if
none matches.

## Run the coordinator

From the repository root, with the database reachable (or use a builder fixture instead):

```powershell
$env:PYTHONPATH = "backend/src;backend/tests"; .venv\Scripts\python -m trajectory_builder.representative_study.server
```

Open <http://localhost:5175>. Restart the server after changing any Python file; UI files are served fresh.

1. **Search**: draw areas A and B, choose dates and times, and set the epsilons (default 100, 250 and 500 m).
   Each epsilon turns its largest clusters (at least *Min trips*) into tasks. Click a task chip to preview it.
   Run as many searches as you like: every search in the list goes into the study.
   - **Save searches** downloads the list, so you can close the page and continue later.
   - **Add from files** adds the searches from saved lists or exported study pages, so searches made in
     different sessions (or by different people) can be combined into one study. A search that is already
     in the list is skipped, and loaded searches are renumbered so their tasks never clash.
   - **Choose tasks**: every task has a checkbox; untick it to leave it out of the study (click its label
     to preview it). *Include all* and *Exclude all* do the same for a whole search. ↻ marks a task whose
     cluster, or its representative route, is also a task at a larger ε in the same search; *Leave out repeated
     clusters* unticks those and keeps each at its largest ε. Unticked tasks stay in saved search files.
2. **Export**: optionally limit **Tasks per ε** (blank means all). Each ε then keeps its largest clusters,
   taken in turn from each search so every A-to-B pair stays represented. Then download the participant page. It is one HTML file that needs no server, only internet for
   the map. Send it to every participant and keep a copy: the analysis needs it.
3. **Participants** see the cluster's trips as thin purple lines (a fixed random sample when there are more
   than *Trips shown*) and a few numbered, coloured routes. They **tick every route they would accept** as a
   representation of the group, or choose *None of these*, and may mark one ticked route as the best (★).
   Tasks and route numbers are shuffled per participant. They download `answers-<name>.json` and send it back. Progress is kept in
   their browser if they reload.
4. **Analyse**: load the study page and all answer files.

## The candidates

Nobody can judge a hundred overlapping lines, so each task offers up to *Candidates / task* routes:

- the algorithm's representative, always;
- the most central trip of the cluster: the one with the smallest average gap to all others;
- the next most central trips,

skipping any route within *Min. Fréchet gap* (default 20 m) of a route already chosen. That is the same
measure as epsilon, so in an ε = 100 m cluster a route 20 to 50 m from the representative can be offered.
The representative therefore competes with the strongest different alternatives, not with outliers that
are easy to rule out. A cluster where no other route is far enough away is skipped and listed under its search.

Routes that are 20 to 50 m apart by Fréchet distance often run along the same streets for most of the way
(their average gap is usually under 20 m), so they can look alike; the number labels sit where they differ.

**Average gap** is the mean distance from each route to the nearest point of the other, both ways. Unlike
Fréchet distance (the single worst gap), one GPS jump or a different crossing point of the area border
does not make two trips on the same road look far apart.

## What the numbers mean

Every participant judges every candidate, so each (participant, route) is one judgement.

| Column | Meaning |
| --- | --- |
| Algorithm / Central / Others accepted | Share of judgements where that kind of route was ticked as acceptable |
| Only alg. : only central | Participants who accepted the algorithm's route but not the most central one, against the reverse |
| p | Sign test on those two counts; below 0.05 means one is clearly accepted more often |
| All / None | How often a participant accepted every route, or none |
| Best | Routes marked best: algorithm / central / other. With one ticked route, that route counts as the best |
| Agreement | How often two participants made the same decision about the same route |

Tasks where both or neither of the algorithm's and the central route were accepted say nothing about which is
better, so the sign test leaves them out. A high *All* share at small ε means the routes are interchangeable there.
"Download every judgement as CSV" gives one row per participant and route, with `accepted` and `best` (0 or 1),
the route's role, average gap and Fréchet distance to the representative, centrality and popularity rank.

Answer files from pages exported before this change (one route picked per task) are still analysed, with
the earlier table: how often the algorithm's and the central route were picked, compared with guessing.
The two kinds of answers cannot be analysed together.

"Show the algorithm's choice after each task" is off by default: with it on, participants learn which route
is the algorithm's. Use it only for demonstrations, or compare early and late tasks using `order` in the answers.
