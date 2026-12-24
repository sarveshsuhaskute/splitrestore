# Mapping the private version to OpenStack

> **OpenStack was not installed or tested in this project.** This document is a design exercise. It shows which OpenStack
> service would take over the role of each container of the private deployment.

| Private version (what really runs) | OpenStack component | Role and what would change |
|---|---|---|
| Docker on one Mac | **Nova** (compute) | API and worker containers would run on virtual machines |
| Compose network `splitrestore-net` | **Neutron** (networking) | One private network for the stores, one for the app, and a router |
| Ports bound to 127.0.0.1 | **Neutron security groups** | Only the API would be reachable from outside |
| Container images | **Glance** (images) | A Debian ARM64 or x86 image with the app |
| PostgreSQL container and volume | **Trove** (databases) or Nova + **Cinder** (block storage) | The database files would live on a Cinder volume |
| SeaweedFS (S3 API) | **Swift** (object storage), or Ceph RGW | Swift has an S3-compatible API layer, so the same client code could be used after testing |
| RabbitMQ | **RabbitMQ on Nova** | Zaqar offers queues, but the app speaks AMQP. OpenStack itself also uses RabbitMQ internally |
| `.env` passwords | **Barbican** (secrets) | Secrets would no longer be in a file |
| Local users | **Keystone** (identity) | Separate roles for operator, backup job and app |
| `compose.yaml` | **Heat** (orchestration), or OpenTofu with its OpenStack provider | The stack would be described as a template |
| Dashboard's store status | **Horizon** and **Ceilometer** | Infrastructure view only. Correctness checks would still need SplitRestore |
| SplitRestore backups | **Cinder snapshots and backups**, **Freezer** | See below |

## What this means for backups

- Cinder can snapshot several volumes together with a **consistency group (generic volume group)** if the storage driver supports it. That is
  the infrastructure version of SplitRestore's aligned plan and would remove TORN damage between stores on those volumes.
- Swift objects are not on a Cinder volume. Files and database would still be saved at different times, so the backup order would still matter.
- The payment company is outside the cloud. EXTERNAL damage would remain, exactly as in the experiments.

## Steps for a real test

1. Install DevStack or Kolla-Ansible on a Linux machine with at least 16 GB of memory. It is not supported directly on macOS.
2. Create the network, security groups, two volumes and three instances.
3. Run the app containers on the instances and point `SR_PG_DSN`, `SR_S3_URL` and `SR_RABBIT_URL` to them.
4. Extend the allow list in `splitrestore/safety.py` on purpose. It refuses every remote address today.
