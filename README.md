# Import data

For a new dataset:

1. Write a script that converts each raw trajectory to `UniformedTrajectories`. See `read_porto_trajectories` in [import_data.py](backend/src/runners/import_data.py).
2. Set the city's thresholds in [cleaning_config.py](backend/src/config/cleaning_config.py). In `import_data.py`, add the dataset to `DATASETS` and the command-line choices, and select its reader.
3. Set the dataset path in the root `.env` (for example, `PORTO_DATASET_PATH` for a CSV or `BEIJING_DATASET_PATH` for a folder of `.txt` files).

Run the importer script for the dataset you want. 
```bash
python -m pip install -r backend/requirements.txt
python backend/src/runners/import_data.py porto
python backend/src/runners/import_data.py beijing
```

# Use UCloud

After restarting the `p7` VM, run `df -h /work/P7` on the VM. Once it shows the UCloud drive, start the database:

```bash
cd /work/P7/p7
docker compose -f docker/database.compose.yml up -d
```

On your machine, use the SSH port from the UCloud job page. Leave this terminal open:

```bash
ssh -N -L 15432:localhost:5432 ucloud@ssh.cloud.sdu.dk -p <port>
```

In your local `.env`, set `DATABASE_HOST=localhost`, `DATABASE_PORT=15432`, `DATABASE_NAME=p7`, `DATABASE_USER=postgres` and `DATABASE_PASSWORD` to the database password from the VM.

To run the app, use `docker compose -f docker/app.compose.yml up --build -d` and open http://localhost:5173.

# Performance and scalability tests

See the [benchmark README](backend/tests/benchmarks/README.md) for the local clustering tests and step-by-step commands to reproduce the report's latency, concurrent-user, CPU and two-server experiments.

# Run local CI

```bash
curl -s https://raw.githubusercontent.com/nektos/act/master/install.sh -o install-act.sh
sudo bash install-act.sh -b /usr/local/bin
```
Choose medium size

To run CI

```bash
act --secret-file .env
```
