# SplitRestore

**Is a cloud app still correct after a disaster, or is it only running?**

A cloud app keeps its data in several stores, and each store is backed up at a slightly different time. After a restore, every service can
report success while the data contradicts itself. SplitRestore runs a demo app, backs it up, destroys it, restores it and finds the damage:

> "Box B-018 is marked safe, but it overheated at 10:42. The orders backup was taken at 10:41:00 and the sensor backup was taken at 10:44:00."

It then searches for the backup timing that causes the worst damage and recommends a safer schedule, tested on runs it has never seen.

Course project for BCSE408L Cloud Computing (VIT) by Sarvesh Suhas Kute. All customers are invented. Nothing runs in a real cloud, and it costs nothing.

## Quick start

You need a Mac with Apple Silicon, [Docker Desktop](https://www.docker.com/products/docker-desktop/) (running) and [uv](https://docs.astral.sh/uv/) (`brew install uv`).
Allow 12 GB of free disk space (images, build cache and Python packages) and 6 GB of free memory.

```bash
make setup
```

```bash
make demo
```

The dashboard opens at <http://localhost:8090>. Go to **Disaster demo** and press the five buttons from left to right.

## Commands

| Command | What it does |
|---|---|
| `make setup` | Installs pinned packages, trains the risk model, builds the images |
| `make demo` | Starts both deployments and the dashboard |
| `make demo-cli DEP=public` | The whole disaster in the terminal (`DEP=private` is the default) |
| `make test` | All tests, including both deployments end to end |
| `make test-unit` | Only the tests that need no containers |
| `make experiments` | Runs E1 to E9 and draws every chart and table (about 45 minutes) |
| `make experiments-fast` | Only E1, E2, E3, E6 and E7, without containers (about 2 minutes) |
| `make k8s` | Only E9: scaling, failover and autoscaling on a small Kubernetes cluster in Docker |
| `make cloudsim`, `make vm-snapshot` | Extras |
| `make clean` | Removes containers, volumes, images and build files. Results and documents stay |

Do not use the disaster demo while `make test`, `make experiments` or `make k8s` is running. They share the same stores.

## How it is built

| Part | Public style | Private style |
|---|---|---|
| Orders, sensors | DynamoDB | PostgreSQL |
| Files | S3 | SeaweedFS |
| Queue | SQS | RabbitMQ |
| App | Lambda | API container and two workers |
| Protections (off by default) | Idempotency key, transactional outbox | The same |
| Connections | Local HTTP to the emulator | TLS only, own certificate authority |
| Created with | OpenTofu on the [Floci](https://github.com/floci-io/floci) emulator | Docker Compose |

| Folder | Content |
|---|---|
| `medroute/` | The demo app. One copy of the business logic for both deployments |
| `splitrestore/` | Event log, fast and real engine, rules, search, risk model, schedule, reports, API |
| `config/` | [rules.yaml](config/rules.yaml): correctness rules and severities. [settings.yaml](config/settings.yaml): SLA targets, traffic, search |
| `infra/` | OpenTofu files for the public version, Kubernetes manifests for E9 |
| `dashboard/` | React dashboard with eight pages |
| `experiments/`, `results/` | Scripts, raw CSV files, charts and tables |
| `extras/` | CloudSim Plus simulation, Linux VM snapshot test |

## Documents

[Report](docs/REPORT.md) · [Guide through the code](docs/CODE_GUIDE.md) · [Demo script](docs/DEMO_SCRIPT.md) · [Viva questions](docs/VIVA.md) · [Slides](docs/SLIDES.md) · [Syllabus map](docs/SYLLABUS_MAP.md) ·
[OpenStack map](docs/OPENSTACK_MAP.md) · [AWS guide](docs/AWS_DEPLOYMENT_GUIDE.md) · [Decisions](DECISIONS.md) · [Progress](PROGRESS.md)

## Safety

- Every wipe first checks that the target is on this computer, that the server really is this project's own server, and that the resource name belongs to
  this project. Tests prove that a real AWS address and a foreign local PostgreSQL are refused.
- All ports are bound to 127.0.0.1. Passwords and the backup key are random and stay in `.env`, which git ignores.
- Backups of files, queue and PostgreSQL are encrypted, and a changed backup is refused. If you delete `.env`, old backups cannot be read any more.
- `make k8s` starts one privileged container for the cluster and removes it afterwards.
- The emulator container gets access to the Docker socket because it starts one container per Lambda environment. This gives it control over
  Docker on your computer. Stop it with `make clean` when you do not need it.

## Troubleshooting

| Problem | Solution |
|---|---|
| "Start Docker Desktop first" | Open Docker Desktop and wait until it says that the engine is running |
| Containers stay in the state "Created" | Restart Docker Desktop, then run `make demo` again |
| Everything is very slow, or a step times out | Usually too little memory. Check `memory_pressure \| tail -1`, close large programs (local AI models need many GB) and try again |
| A store is shown as down after an aborted run | `make up` empties and restarts both deployments |
| "port is already allocated" | Another program uses 8090 or a port between 47100 and 47700. Stop it, or change the port in `compose.yaml` and in `splitrestore/deployments/base.py` |
| The public deployment is empty after a restart | The emulator keeps data in memory. `make up` creates the resources again |
| "No experiment results yet" in the dashboard | Run `make experiments`, or `make experiments-fast` and then `make images demo` |
