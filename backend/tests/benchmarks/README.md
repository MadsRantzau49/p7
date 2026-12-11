# Performance and scalability

## Setup

```bash
cd backend/tests/benchmarks
python setup_benchmarks.py
```

## Benchmarks

```bash
python performance.py
python scalability.py
python date_ranges.py
python database_performance.py
```

These runners update the measurements for the report's performance tables. No pytest is needed.

`route_quality.py` is kept for the clustering-results tables.

## Scaling

UCloud:

```bash
python serve.py --all
```

WSL (separate terminal):

```bash
ssh -NT -p PORT \
  -L 15432:localhost:5432 \
  -R 18624:localhost:18624 ucloud@ssh.cloud.sdu.dk
```

### Concurrent users

WSL:

```bash
python serve.py --port 18624
```

UCloud:

```bash
python concurrent_users.py
```

### Vertical and horizontal scaling

Stop the WSL `serve.py` and configure `benchmark_config.py`.

WSL:

```bash
python cpu_scaling.py
python combined_scaling.py
```

## Results

Performance and scaling results are saved in `runs/`. `python route_quality.py` prints the clustering-results tables.

## Optional pytest benchmarks

From the repository root, run either group explicitly:

```bash
pytest backend/tests/benchmarks -m slow
pytest backend/tests/benchmarks -m extra_test
```

Both groups are excluded from the default test run. The largest CSV cases may skip when RAM or free disk space is insufficient.
