"""Generate synthetic clustering fixtures from a fixed seed."""

from collections.abc import Iterator
from math import isqrt
from pathlib import Path
from random import Random

from benchmarks.datasets import PORTO, XY, Row, fixture_origin, load_prefix, write_csv


def generated_rows(workload: str, count: int, seed: int, base: Path) -> Iterator[Row]:
    """Generate nested prefixes: changing count never changes any preceding row."""
    rng = Random(seed)
    templates: list[XY] = []
    if workload == "porto-jitter":
        paths = load_prefix(base)
        templates = [[(p.x, p.y) for p in path.projected_points] for path in paths]
    if workload == "dense" and count > 2**27:
        raise ValueError("dense supports up to 2^27 distinct patterns")
    for i in range(count):
        xy: XY
        if workload == "porto-jitter":
            template = rng.choice(templates)
            dx, dy = rng.uniform(-12, 12), rng.uniform(-12, 12)
            xy = [
                (round(x + dx + rng.uniform(-3, 3), 2), round(y + dy + rng.uniform(-3, 3), 2))
                for x, y in template
            ]
        elif workload == "spread":
            # Fill successive square shells, rather than a line that would wrap around the earth.
            pair = i // 2
            side = isqrt(pair)
            offset = pair - side**2
            col, row = (offset, side) if offset <= side else (side, 2 * side - offset)
            x, y = 600 * col, 600 * row + round(rng.uniform(-5, 5), 2)
            xy = [(x, y), (x + 100, y + 20), (x + 200, y)]
        elif workload == "dense":
            # Common endpoints and bounds. A differing bit puts a vertex >100 m from the other curve.
            pattern = (i * 2654435761 + seed) % 2**27
            xy = [(0, 0), (500, 300)]
            xy.extend((500 * (bit + 2), 300 * ((pattern >> bit) & 1)) for bit in range(27))
            xy.append((14500, 0))
        else:
            raise ValueError(f"Unknown workload: {workload}")
        yield i + 1, i + 1, xy


def generate_csv(path: Path, workload: str, count: int, seed: int, base: Path) -> tuple[int, Path]:
    """Write builder-compatible GPS rows, keeping jittered templates in their original region."""
    if workload == "porto-jitter" and path.resolve() == base.resolve():
        raise ValueError("Output must differ from the template CSV")
    origin = fixture_origin(base) if workload == "porto-jitter" else PORTO
    return write_csv(path, generated_rows(workload, count, seed, base), origin=origin)
