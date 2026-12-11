"""Edit these settings once on each machine; then run the benchmark scripts directly."""

# Database credentials are read from the repository root .env (never stored in results).
DATABASE_NAME = ""  # Optional benchmark-only override. Current schema/data: p7 (not legacy p7_old).
PRIMARY_URL = "http://127.0.0.1:18621"
SECOND_URL = ""  # Optional second UCloud process: http://127.0.0.1:18622
WSL_URL = ""  # Optional WSL backend: http://127.0.0.1:18624

# Used only by cpu_scaling.py and combined_scaling.py, launched on WSL.
SSH_HOST = "ucloud@ssh.cloud.sdu.dk"
SSH_PORT = 2132  # Current SSH port on the UCloud job page.
REMOTE_REPO = "/work/P7/p7"
REMOTE_PYTHON = "/work/P7/p7/venv/bin/python"
CLOUD_URL = "http://127.0.0.1:18630"  # Four-worker UCloud backend for combined scaling.
WSL_PORT = 18624
CPU_SETS = ("0", "0-1", "0-3")
DOCKER_IMAGE = "p7-benchmarks:local"
DOCKER_PYTHON_IMAGE = "python:3.12-slim"  # Match the UCloud API's Python version for two-host comparisons.
