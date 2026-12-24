# BCSE408L syllabus map

The module titles below follow the usual structure of BCSE408L Cloud Computing. The official syllabus could not be found online
(VIT's page for it returned "not found" on 24 December 2026), so **check the titles against your course handout**. The files and features are exact.

| Module | Where it is in this project |
|---|---|
| **1. Introduction and cloud models** | Service and deployment models: [README](../README.md) and the NIST table below. Public and private versions of one app: [public.py](../splitrestore/deployments/public.py), [private.py](../splitrestore/deployments/private.py) |
| **2. Virtualization and containers** | [compose.yaml](../compose.yaml), [app.Dockerfile](../docker/app.Dockerfile). Kubernetes: [medroute.yaml](../infra/k8s/medroute.yaml). Virtual machine snapshot and restore: [extras/vm-snapshot](../extras/vm-snapshot/README.md) |
| **3. Cloud architecture and services** | Lambda, DynamoDB, S3, SQS: [main.tf](../infra/public/main.tf), [aws.py](../medroute/aws.py). Event-driven design: [handlers.py](../medroute/handlers.py). OpenStack: [OPENSTACK_MAP.md](OPENSTACK_MAP.md) |
| **4. Resource management, scheduling and SLA** | Backup scheduling: [schedule.py](../splitrestore/schedule.py). RPO and RTO: [sla.py](../splitrestore/sla.py), [settings.yaml](../config/settings.yaml). Real scaling, failover and autoscaling: [k8s.py](../experiments/k8s.py). VM scaling simulation: [extras/cloudsim](../extras/cloudsim/src/main/java/splitrestore/RecoverySimulation.java) |
| **5. Storage and data management** | Consistency between stores: [rules.yaml](../config/rules.yaml), [damage.py](../splitrestore/damage.py). Backup, wipe, restore: [real_engine.py](../splitrestore/real_engine.py) |
| **6. Cloud security** | The CIA table below. Encrypted backups: [vault.py](../splitrestore/vault.py). Certificates: [certs.py](../medroute/certs.py). Guards for destructive commands: [safety.py](../splitrestore/safety.py), [test_safety.py](../tests/test_safety.py). Least-privilege role: [main.tf](../infra/public/main.tf) |
| **7. Cloud tools, platforms and case studies** | OpenTofu, AWS emulator, FastAPI, React, scikit-learn. AWS guide: [AWS_DEPLOYMENT_GUIDE.md](AWS_DEPLOYMENT_GUIDE.md). MedRoute as a case study: [REPORT.md](REPORT.md) |

## NIST model

| NIST characteristic | In this project | Honest limit |
|---|---|---|
| On-demand self-service | `make up` creates every resource from code, without a person at a provider | Local resources only |
| Broad network access | Every service is used over HTTP or a network protocol | Ports are open only to this computer, on purpose |
| Resource pooling | Several containers share one machine. Merchant accounts share one ledger | One user, so no real multi-tenancy |
| Rapid elasticity | Lambda starts more containers when several requests arrive. Kubernetes adds API pods under load (E9) | One laptop, so the pods share its processors |
| Measured service | Recovery steps are timed. Delayed writes and tests are counted | Nothing is billed |

| NIST service model | Example here |
|---|---|
| IaaS | Not used by the app. Shown by the Lima virtual machine and by Nova and Cinder in the OpenStack map |
| PaaS | DynamoDB, S3, SQS and Lambda (functions as a service), on the emulator |
| SaaS | The payment company: we only use its API and cannot restore its data |

| NIST deployment model | Example here |
|---|---|
| Public | The AWS-style version, on an emulator |
| Private | The self-hosted version |
| Hybrid | Either version together with the external payment company comes close |
| Community | Not covered |

## CIA triad

| Goal | What the project does | What is missing |
|---|---|---|
| **Confidentiality** | Random local passwords in `.env`, which git ignores. Ports bound to 127.0.0.1. Fake customers only. The app role cannot read backups. Files, queue and PostgreSQL backups are encrypted (AES-256-GCM). The private stores accept only TLS | The ledger, the recorder and the emulator use plain HTTP inside the local network. DynamoDB backups are left to the service |
| **Integrity** | The main topic. Nine correctness rules, a payment ledger as an independent witness, a control run without a disaster. A changed or swapped encrypted backup is refused at restore | Attacks are otherwise out of scope |
| **Availability** | Tested backups and restores, measured RPO and RTO, at-least-once messages, workers replaced after a crash (E9) | One machine, so the stores have no replicas |
