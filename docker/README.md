## Start backend and frontend (locally)

The backend and frontend run on your own machine. The database runs only on the UCloud VM,
and the backend reaches it through an SSH tunnel. Open the tunnel first.

### 1. Env file

The `.env` in the repo root must contain:

```
DATABASE_HOST=localhost
DATABASE_PORT=15432
DATABASE_NAME=p7
DATABASE_USER=postgres
DATABASE_PASSWORD=<the password from the VM>
```

`docker/app.compose.yml` changes `DATABASE_HOST` to `host.docker.internal` inside the
backend container. So the same `.env` works both for Docker and for running uvicorn directly.

### 2. Open the SSH tunnel

In its own terminal; leave it running:

```bash
ssh -N -L 15432:localhost:5432 ucloud@ssh.cloud.sdu.dk -p <port>
```

- `<port>` is the SSH port shown on the VM job's page in UCloud. It can change when the job restarts.
- `-N` only forwards the port; it opens no shell, so the terminal looks like it hangs. That is correct.
- `15432` instead of `5432`, so it doesn't clash with a PostgreSQL already running on your machine.

### 3. Start the app

```bash
docker compose -f docker/app.compose.yml up --build -d
```

## Start trajectory builder

```bash
docker compose -f docker/trajectory-builder.compose.yml up --build -d
```

Open http://localhost:5174. The **Representative check** page
(http://localhost:5174/representatives.html) has three tabs:

1. **Build**: draw areas A and B and add searches; each adds a random sample of its clusters
   within a size range (default 3–10, at most 8 per search) to a test set.
2. **Review**: for each cluster, pick the subtrajectory you find most representative, then reveal
   the clustering's representative and the distance between them. Download your answers as a file.
3. **Compare**: load two reviewers' answer files for the same test set to see where they disagree.

A teammate reviews the same clusters by opening your file in the Review tab; no database needed.
The database source needs the SSH tunnel from above; the fixture sources are only for testing.

Without Docker, from the repo root:

```bash
PYTHONPATH="backend/src;backend/tests" PORT=5174 python -m trajectory_builder.server
```

## Stop everything

```bash
docker compose -f docker/app.compose.yml down
docker compose -f docker/trajectory-builder.compose.yml down
```

## Start the database (when on the server)

The database does **not** start automatically when the VM boots. Docker would start it before
UCloud has mounted `/work/P7`, and Postgres would then create a new, empty database on the
local disk. After a VM restart, check the drive is mounted first, then start it by hand:

```bash
df -h /work/P7 # must show the ucloud-... filesystem, not the local disk
docker compose -f docker/database.compose.yml up -d
```

## Stop the database (when on the server)

```bash
docker compose -f docker/database.compose.yml down
```

## The database server (UCloud)

The shared database runs only on the UCloud VM `p7`.

- PostgreSQL 18 + PostGIS 3.6 + MobilityDB 1.3, database `p7`, user `postgres`
- Data: `/work/P7/pgdata`
- Password: `POSTGRES_PASSWORD` in `/work/P7/p7/.env` on the VM
- The database listens on the VM's own `127.0.0.1:5432`. Connect through SSH (below)

## Connect to the database

DataGrip, with its built-in SSH tunnel:

- General tab: host `localhost`, port `5432`, database `p7`, user `postgres`, the password from the VM
- SSH/SSL tab: tick "Use SSH tunnel". Host `ssh.cloud.sdu.dk`, the job's SSH port, user `ucloud`,
  authentication "Key pair" with your private key

With the tunnel ticked, DataGrip reads the host and port from the VM's side, so the port is 5432.

URLs:

- Frontend: http://localhost:5173
- Backend: http://localhost:8000
- API docs: http://localhost:8000/docs
- Trajectory builder: http://localhost:5174

`-d` runs the containers in the background and returns the terminal immediately.
