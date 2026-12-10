"""CPU control on WSL; the browser subprocess and its clocks always stay on UCloud."""

import hashlib
import itertools
import json
import os
import random
import shlex
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from statistics import median
from urllib.request import urlopen

import benchmark_config as config
from _common import ROOT, SRC, append_json, check_dataset, new_run, runtime_info, summary


def backend_digest():
    """Fingerprint current backend source so mismatched checkouts fail before timing."""
    digest = hashlib.sha256()
    for file in sorted(SRC.rglob("*.py")):
        digest.update(str(file.relative_to(SRC)).encode())
        digest.update(file.read_bytes())
    return digest.hexdigest()


def plan(combined=False):
    """Return the fixed report design without starting servers or submitting searches."""
    if combined:
        configs = [(1, 1), (4, 1), (1, 2), (4, 2)]
        orders = [[0, 1, 3, 2], [1, 2, 0, 3], [2, 3, 1, 0], [3, 0, 2, 1]]
        return [
            dict(city=city, round=r, cores=configs[i][0], servers=configs[i][1], n=16)
            for city in ("Porto", "Beijing")
            for r, order in enumerate(orders, 1)
            for i in order
        ]
    orders = list(itertools.permutations((1, 2, 4)))
    random.Random(715).shuffle(orders)
    rows = []
    for r, order in enumerate(orders, 1):
        workloads = [("Porto", 1), ("Beijing", 1), ("Porto", 16), ("Beijing", 16)]
        if r % 2 == 0:
            workloads.reverse()
        rows.extend(dict(city=city, round=r, cores=k, servers=1, n=n) for k in order for city, n in workloads)
    return rows


def cpu_index(cores):
    return {1: 0, 2: 1, 4: 2}[cores]


def cgroup_for(name):
    """Locate a local Docker container's cgroup v2 CPU and memory accounting."""
    pid = subprocess.check_output(["docker", "inspect", "-f", "{{.State.Pid}}", name], text=True).strip()
    group = Path(f"/proc/{pid}/cgroup").read_text().strip().split("::")[1]
    path = Path("/sys/fs/cgroup") / group.lstrip("/")
    if not (path / "cpu.stat").is_file():
        raise RuntimeError("Need a local Linux Docker daemon with host-visible cgroup v2.")
    return path


def cpu_seconds(group):
    return (
        int(dict(line.split() for line in (group / "cpu.stat").read_text().splitlines())["usage_usec"]) / 1e6
    )


def set_cpus(name, group, cores):
    setting = config.CPU_SETS[cpu_index(cores)]
    subprocess.run(
        ["docker", "update", "--cpuset-cpus", setting, name], check=True, stdout=subprocess.DEVNULL
    )
    if (group / "cpuset.cpus.effective").read_text().strip() != setting:
        raise RuntimeError("Effective CPU affinity differs from the requested CPU set.")
    if (group / "memory.max").read_text().strip() != str(3 * 1024**3):
        raise RuntimeError("API memory limit must stay at 3 GiB.")


@contextmanager
def local_api(out):
    """Build the current backend, own one API container, retain logs and stop only that container."""
    dockerfile = f"""FROM {config.DOCKER_PYTHON_IMAGE}
COPY backend/requirements.txt /requirements.txt
RUN pip install --no-cache-dir -r /requirements.txt
"""
    with (out / "build.log").open("w") as log:
        subprocess.run(
            ["docker", "build", "-t", config.DOCKER_IMAGE, "-f", "-", str(ROOT)],
            input=dockerfile,
            text=True,
            stdout=log,
            stderr=log,
            check=True,
        )
    name = "p7-bench-" + uuid.uuid4().hex[:10]
    cmd = [
        "docker",
        "run",
        "-d",
        "--name",
        name,
        "--cpuset-cpus",
        config.CPU_SETS[2],
        "--memory",
        "3g",
        "--memory-swap",
        "3g",
        "--network",
        "host",
        "--env-file",
        str(ROOT / ".env"),
        "-e",
        "DATABASE_HOST=127.0.0.1",
        "-e",
        "DATABASE_PORT=15432",
        "-e",
        f"DATABASE_NAME={os.environ['DATABASE_NAME']}",
        "-v",
        f"{ROOT}:/repo:ro",
        config.DOCKER_IMAGE,
        "python",
        "/repo/backend/tests/benchmarks/serve.py",
        "--port",
        str(config.WSL_PORT),
        "--workers",
        "4",
    ]
    # Refuse a port already served by another process.
    import socket

    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", config.WSL_PORT))
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                with urlopen(f"http://127.0.0.1:{config.WSL_PORT}/api/subtrajectories/health", timeout=2):
                    break
            except OSError:
                time.sleep(0.5)
        else:
            raise RuntimeError("WSL API/database unavailable; check .env and the port-15432 tunnel.")
        group = cgroup_for(name)
        metadata = subprocess.check_output(
            [
                "docker",
                "exec",
                name,
                "python",
                "-c",
                "import sys,json; sys.path.insert(0,'/repo/backend/tests/benchmarks'); "
                "from _common import runtime_info; print(json.dumps(runtime_info()))",
            ],
            text=True,
        )
        (out / "api-environment.json").write_text(metadata)
        (out / "deployment.json").write_text(
            json.dumps(
                {
                    "workers": 4,
                    "memory_bytes": 3 * 1024**3,
                    "cpu_sets": config.CPU_SETS,
                    "wsl_port": config.WSL_PORT,
                    "ssh_host": config.SSH_HOST,
                    "ssh_port": config.SSH_PORT,
                    "remote_repo": config.REMOTE_REPO,
                    "backend_sha256": backend_digest(),
                    "database": os.environ.get("DATABASE_NAME"),
                },
                indent=2,
            )
            + "\n"
        )
        yield name, group
    finally:
        with (out / "api.log").open("w") as log:
            subprocess.run(["docker", "logs", name], stdout=log, stderr=log, check=False)
        subprocess.run(["docker", "rm", "-f", name], check=True, stdout=subprocess.DEVNULL)


async def browser_worker(combined=False, city=None):
    """JSON-lines protocol over SSH; no SSH time is included in browser burst clocks."""
    from concurrent_users import CASES, _prepare_page, measure_burst
    from playwright.async_api import async_playwright

    check_dataset()
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        pages, extra = {}, {}
        names = [city] if city is not None else list(CASES)
        for name in names:
            corners, start, end, _ = CASES[name]
            pages[name] = [
                await _prepare_page(browser, f"http://127.0.0.1:{config.WSL_PORT}", corners, start, end)
                for _ in range(16)
            ]
            await measure_burst(pages[name], name)
            if combined:
                extra[name] = [
                    await _prepare_page(browser, config.CLOUD_URL, corners, start, end) for _ in range(8)
                ]
                await measure_burst(extra[name], name)
        print(
            json.dumps(
                {
                    "ready": True,
                    "backend_sha256": backend_digest(),
                    **runtime_info(),
                    "browser": browser.version,
                }
            ),
            flush=True,
        )
        for line in sys.stdin:
            trial = json.loads(line)
            selected = pages[trial["city"]][: trial["n"]]
            if combined and trial["servers"] == 2:
                selected = selected[:8] + extra[trial["city"]]
            result = await measure_burst(selected, trial["city"])
            print(json.dumps({**trial, **result}), flush=True)
        await browser.close()


@contextmanager
def remote_browser(out, combined, city=None):
    script = "combined_scaling.py" if combined else "cpu_scaling.py"
    remote = Path(config.REMOTE_REPO) / "backend/tests/benchmarks" / script
    command = [config.REMOTE_PYTHON, str(remote), "--browser"]
    if city:
        command.append(city)
    with (out / "browser.log").open("a") as log:
        process = subprocess.Popen(
            [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=10",
                "-p",
                str(config.SSH_PORT),
                config.SSH_HOST,
                shlex.join(command),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
            text=True,
            bufsize=1,
        )
        assert process.stdin is not None and process.stdout is not None
        try:
            line = process.stdout.readline()
            if not line:
                raise RuntimeError(f"UCloud browser failed; see {out / 'browser.log'}")
            ready = json.loads(line)
            if not ready.get("ready") or ready.get("backend_sha256") != backend_digest():
                raise RuntimeError("WSL and UCloud backend source differs. Sync the same checkout first.")
            append_json(out / "remote-environment.jsonl", ready)
            yield process
            process.stdin.close()
            if process.wait(timeout=30) != 0:
                raise RuntimeError(f"UCloud browser exited with an error; see {out / 'browser.log'}")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def run(combined=False):
    """Control CPU allocations on WSL and retain every verified remote browser observation."""
    out = new_run("combined" if combined else "cpu")
    trials = plan(combined)
    append_json(out / "plan.jsonl", trials)
    rows = []
    with local_api(out) as (name, group):
        batches = (
            [[t for t in trials if t["city"] == city] for city in ("Porto", "Beijing")]
            if combined
            else [trials]
        )
        for batch in batches:
            set_cpus(name, group, 4)
            with remote_browser(out, combined, batch[0]["city"] if combined else None) as browser:
                assert browser.stdin is not None and browser.stdout is not None
                for trial in batch:
                    set_cpus(name, group, trial["cores"])
                    before = cpu_seconds(group)
                    print(json.dumps(trial), file=browser.stdin, flush=True)
                    line = browser.stdout.readline()
                    if not line:
                        raise RuntimeError(f"Browser failed during {trial}; see {out / 'browser.log'}")
                    row = json.loads(line)
                    if any(row.get(k) != v for k, v in trial.items()) or len(row["times"]) != trial["n"]:
                        raise ValueError(f"Unexpected result for {trial}")
                    row["api_cpu_s"] = cpu_seconds(group) - before
                    append_json(out / "measurements.jsonl", row)
                    rows.append(row)
                    print(f"{trial}: burst={row['burst_s']:.3f}s", flush=True)
    lines = []
    for city, n, cores, servers in dict.fromkeys((r["city"], r["n"], r["cores"], r["servers"]) for r in rows):
        selected = [
            r for r in rows if (r["city"], r["n"], r["cores"], r["servers"]) == (city, n, cores, servers)
        ]
        times = [t for r in selected for t in r["times"]]
        lines.append(
            f"{city} users={n} cores={cores} servers={servers}: "
            f"median={median(times):.3f}s max={max(times):.3f}s "
            f"rate={median(n / r['burst_s'] for r in selected):.3f}/s "
            f"within10={sum(t <= 10 for t in times)}/{len(times)}"
        )
    summary(out, lines)
