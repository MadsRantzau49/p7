import subprocess
from pathlib import Path
from shutil import which

if __name__ == "__main__":
    if not which("docker"):
        raise SystemExit("Install and start Docker, then run this script again.")

    root = Path(__file__).resolve().parent
    print("Building rapport.pdf...", flush=True)
    try:
        image = subprocess.check_output(["docker", "build", "-q", "."], cwd=root, text=True).strip()
        pdf = subprocess.check_output(["docker", "run", "--rm", image])
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode) from error
    (root / "rapport.pdf").write_bytes(pdf)
    print("Created rapport.pdf")
