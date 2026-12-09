"""Shared settings for the cluster validation experiment."""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "output"
BACKEND_SRC = HERE.parents[1] / "backend" / "src"

# Make the backend's own extraction and clustering code importable.
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

# The two Porto queries from the NF1 experiment (backend/tests/benchmarks/route_quality.py):
# the same small start and end areas, departures 10-14 and 15-19 local time, all dates.
PORTO_A = (-8.63903045654297, 41.17012603929165, -8.60435485839844, 41.18692242290296)
PORTO_B = (-8.621864318847658, 41.11893512913006, -8.588218688964846, 41.12617667363367)
QUERIES = {
    "porto_10_14": (PORTO_A, PORTO_B, 10),
    "porto_15_19": (PORTO_A, PORTO_B, 15),
}

EPSILONS = (25, 50, 100, 200)
# Two traversals drove the same real route when their matched road paths overlap at least this much.
OVERLAP_THRESHOLDS = (0.8, 0.9)

OSRM_URL = "http://127.0.0.1:5005"
