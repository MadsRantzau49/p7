"""NF2: real database traversals, nested input doublings, one warm-up and five repetitions."""

import argparse
import gc
import logging
import random
from statistics import median
from time import perf_counter

from _common import append_json, check_dataset, new_run, summary
from workloads import CASES, SIZES


def run():
    """Extract once per city; time only the full clustering service on stratified samples."""
    from database.connection import create_db_connection
    from database.repositories.trajectory_repository import TrajectoryRepository
    from models.bounding_box import BoundingBox
    from models.date_range import DateRange
    from services.clustering_service import ClusteringService
    from services.subtrajectory_service import SubtrajectoryService

    check_dataset()
    out = new_run("nf2")
    logging.basicConfig(filename=out / "clustering.log", level=logging.INFO)
    rows = []
    for city, case in CASES.items():
        with create_db_connection() as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            box_a, box_b = (BoundingBox(*b) for b in case["wide"])
            pool = SubtrajectoryService(TrajectoryRepository(conn)).find_subtrajectories(
                box_a, box_b, DateRange()
            )
        if len(pool) < max(SIZES):
            raise ValueError(f"{city}: need at least {max(SIZES)} traversals; got {len(pool)}")
        lengths = [len(piece.points) for piece in pool]
        indices = sorted(range(len(pool)), key=lengths.__getitem__)
        bands = [indices[i * len(pool) // 16 : (i + 1) * len(pool) // 16] for i in range(16)]
        rng = random.Random(42)
        for band in bands:
            rng.shuffle(band)
        samples = {n: [pool[i] for i in sorted(i for band in bands for i in band[: n // 16])] for n in SIZES}
        sample = []
        for repeat in range(6):
            for n in rng.sample(SIZES, len(SIZES)):
                sample = samples[n]
                gc.collect()
                start = perf_counter()
                routes = ClusteringService().find_routes(sample, 100)
                seconds = perf_counter() - start
                if not routes or sum(len(r.members) for r in routes) != n:
                    raise ValueError("Incomplete clustering result")
                row = dict(
                    city=city,
                    n=n,
                    repeat=repeat,
                    seconds=seconds,
                    pool=len(pool),
                    points=sum(len(t.points) for t in sample),
                    median_points=median(len(t.points) for t in sample),
                    clusters=len(routes),
                )
                rows.append(row)
                append_json(out / "nf2.jsonl", row)
                print(f"{city} n={n}, round {repeat}: {seconds:.3f}s", flush=True)
                del routes
        del pool, samples, sample
    lines, passed = [], True
    for city in CASES:
        previous = None
        for n in SIZES:
            seconds = median(
                r["seconds"] for r in rows if r["city"] == city and r["n"] == n and r["repeat"] > 0
            )
            ratio = seconds / previous if previous is not None else None
            lines.append(f"{city} n={n}: median={seconds:.3f}s ratio={ratio if ratio else '-'}")
            passed &= ratio is None or ratio < 4
            previous = seconds
    summary(out, [*lines, "NF2: " + ("PASS" if passed else "FAIL")])


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    run()
