# Decisions

| # | Decision | Reason |
|---|---|---|
| 1 | AWS emulator: Floci 2.7.0, pinned | No account or token, ARM64 image, MIT licence. The smoke test proved S3, DynamoDB (with native backup and restore), SQS, Lambda in real containers, and the SQS trigger for Lambda. fakecloud and Moto were therefore not needed. |
| 2 | OpenTofu runs from its official container image | Nothing extra has to be installed on the Mac. |
| 3 | One copy of the business logic (`medroute/handlers.py`), written as generators | Lambda, the worker containers, the simulator and the fast engine all run the same code, so an engine disagreement points to storage or timing and not to two versions of the logic. |
| 4 | The disaster happens at the end of the log, when the app is idle | "No disaster" must report zero damage. A disaster in the middle of a request would mix crash damage with backup damage. |
| 5 | A fourth label, UNFINISHED, next to TORN, LOST and EXTERNAL | The brief asks for lost queue messages to be handled explicitly. A problem is TORN only if the missing write happened before one of the two backups, so that a timing gap really is the cause. Otherwise the lost message is the cause and it is UNFINISHED. |
| 6 | LOST does not repeat records that another problem already names | Otherwise one missing file would score twice. The raw number of missing records is always shown as well. |
| 7 | The worker does not ask the payment company before charging | A realistic weakness that lets a restored queue message charge a customer twice. The repair step fixes it. |
| 8 | A backup can split "record saved" from "message sent" | Found by a property test. Even perfectly aligned backups, including the queue, can leave a job without its message. The transactional outbox pattern would prevent it. |
| 9 | Money in paise and temperatures in tenths of a degree, as integers | Every store returns exactly the same value, so states can be compared for equality. |
| 10 | Write pause model: writes wait until the pause ends | Every backup taken inside the pause sees the same instant. |
| 11 | Terraform files and the AWS provider are baked into a small image | Bind-mounting a folder below `~/Downloads` waits for a macOS permission and blocked every container start in Docker Desktop. No project folder is mounted into a container now. |
| 12 | The worst-case search maximises TORN damage by default | Searching for the most total damage has a trivial answer: back up as early as possible, because an older backup loses more. Total damage can still be selected. |
| 13 | The safer schedule is chosen by the score of all broken rules, whatever their category | Records that are simply gone depend on how old the backup is, and only more frequent backups help. The first version used torn + external + unfinished and gave the recommended plan a perfect zero, because orders rebuilt without a prescription were labelled LOST. That flattered the plan, so the measure was changed. |
| 14 | Backup times to test for the sensors store include the moments when a box is marked unsafe | Found by a test with a hand-computed answer. At those moments the cause changes from "lost message" to "timing gap" although the content of the backup does not change. |
| 15 | The risk model predicts each damage category separately and runs on one thread | One model serves both search goals. More threads made small predictions slower. |
| 16 | Wiping PostgreSQL drops the schema with all tables, not the database itself | It destroys the same data without forcing a full flush to disk. |
| 17 | App workers use the standard-library web server for their control endpoints | They start several times faster than with FastAPI. The private API, ledger, recorder and control service use FastAPI. |
| 18 | In E1 all backups end at the same moment and the first one starts earlier | The newest backup then has the same age for every gap, so an increase is caused by the gap. |
| 19 | E4 and E5 measure each deployment while the other one is stopped, and record the machine load | The first timing run was discarded. Image builds were running at the same time and made recoveries up to 30 times slower. The agreement results of that run were the same. |
| 20 | The recorder uses a monotonic clock | The clock of Docker's virtual machine jumped backwards during a live run, and a backup seemed to end before it started. |
| 21 | Private style files use SeaweedFS 4.59 | Active project (release of 21 December 2026), ARM64 image, S3 API. MinIO and Garage were not needed. |
| 22 | PostgreSQL backups use `COPY` inside one repeatable-read transaction instead of `pg_dump` | The control container has no matching `pg_dump` 17. The method also saves all tables of one database as of one instant. |
| 23 | Wiping the public files store deletes the objects but keeps the empty bucket | The Terraform state stays valid. All data is gone in both cases. |
| 24 | The disaster demo runs traffic 20 times faster than real time | 30 virtual minutes fit into 90 seconds. The backup duration in virtual time is therefore longer than it would be in reality, which makes the live effect easier to see. |
| 25 | Ports 47100 to 47700, and every wipe checks the identity of the server | During development another project on the same Mac started its own PostgreSQL on port 55432, which this project used at that time. A local address is therefore not proof enough. Our server has the cluster name `splitrestore`, and the emulator must contain MedRoute's function. |
| 26 | Live experiments use heavy traffic | With small traffic no customer wrote during the short backups, so live mode could not show a difference. |
| 27 | A test compares the numbers quoted in the documents with `results/summary.json` | The risk model was trained again after the search boundaries were corrected, and three quoted values had changed in the third digit. |
| 28 | The dashboard hides the store status when the control service does not answer | It used to keep showing the last green status next to the error. An old green light is exactly the mistake this project warns about. |
| 29 | Idempotency key and outbox are options of the app, off by default | The weak app stays the baseline, and all earlier results stay the same: the event logs without options are identical to the byte. |
| 30 | The outbox keeps a job until it is done, not only until it is sent | A usual outbox forgets a job once the broker has it. After a restore the broker has lost it, so the note must live longer. |
| 31 | A message is recorded just before it is sent | A fast worker could otherwise be recorded as finished before the message was recorded as queued. |
| 32 | Backups are encrypted by SplitRestore (AES-256-GCM) with a key in `.env` | A changed or swapped backup is refused at restore. DynamoDB's own backups cannot be read by the client and are left to the service. |
| 33 | The private stores accept only TLS, with a certificate authority made during start-up | The key of the authority is never written to disk. Each store can read only its own key. The ledger, recorder and emulator still use plain HTTP inside the local Docker network. |
| 34 | Kubernetes (k3s) runs in one container and only for experiment E9 | It needs a privileged container and more memory. The two normal deployments do not depend on it. |
| 35 | In E9 every write of a worker takes 0.15 s longer | Without this invented delay one worker is already faster than the measurement, and scaling could not be seen. |
| 36 | The first trial of E8 was thrown away | A pacing error let the naive export run up to 66 s instead of 6 s. |
| 37 | Each API pod uses 6 threads and 12 database connections | With 12 threads, four pods used up PostgreSQL's 100 connections and requests failed. |

## Kubernetes platform (`deploy/`)

| # | What we chose | The alternative | Why |
|---|---|---|---|
| 38 | A new folder `deploy/` with kind. The k3s cluster of experiment E9 stays as it is | Extending `infra/k8s` | E9 belongs to the measured results of the course report. In E9 only the app runs in the cluster, here the stores do too. |
| 39 | One node | Three kind nodes | All nodes would be containers on the same laptop. It would look like high availability without being it. |
| 40 | StatefulSet for PostgreSQL, RabbitMQ, SeaweedFS and the ledger, one pod each | Deployment, or several replicas | They need a fixed name and always the same disk. Two PostgreSQL pods would be two different databases, because nothing copies the data between them. |
| 41 | The app starts with `--child`, without its supervisor | The command of Compose | The supervisor would be process 1. It ignored SIGTERM (stopping took 30.2 s and ended with a kill, instead of 0.4 s) and would hide crashes from Kubernetes. |
| 42 | Idempotency key and outbox are switched on | Off, as in the Compose version | Kubernetes may stop a pod in the middle of a job. The job then runs twice, and without the key the customer pays twice. |
| 43 | Liveness never looks at the stores. Readiness looks at them only until the first success | Checking the stores every time | If PostgreSQL is down, restarting the API does not help. If readiness failed too, all API pods would leave the Service at once, and one broken store would become a complete outage. |
| 44 | Secrets are random and created by the script directly in the cluster | A Secret file in Git, or a secret manager | base64 is not encryption, so a file in Git is a leak. A secret manager is too much for a laptop. |
| 45 | Kustomize adds a hash to the name of the ConfigMap | A plain ConfigMap | The app reads its settings only at the start. A new name replaces the pods, a changed plain ConfigMap would not. |
| 46 | `/halt` and `/restart` are switched off in the cluster | Leaving them on | Through the Service any customer could stop a pod. |
| 47 | Metrics have their own port, which is not part of the Service | `/metrics` next to the customer addresses | Customers must not be able to read them. |
| 48 | The charts `prometheus` and `grafana` | `kube-prometheus-stack` | The big chart adds an operator, its own resource types and dozens of alerts. We have three alerts and want to explain each of them. |
| 49 | No Alertmanager | Sending e-mails or chat messages | Nobody is on call for a laptop. Prometheus itself shows which alerts fire. A real system needs it, to group alerts and to reach a person. |
| 50 | Three alerts about what customers notice | An alert for every cause | An alert must mean that somebody has to act. A single killed pod is repaired by Kubernetes and should wake nobody. |
| 51 | The checker counts a problem only if two looks in a row find it, and ignores open jobs while the queue is not empty | Reporting every look | It reads the stores while customers write. An order can be seen before its invoice, which is normal and not damage. |
| 52 | If the checker cannot read the stores, its result disappears and the dashboard shows UNKNOWN | Keeping the last value | An old green light is the mistake this project warns about (see 28). |
| 53 | A backup is good only after it was read back and decrypted completely | Trusting that the upload succeeded | A backup that nobody has read is a hope. Its age is counted from the START, because later writes may be missing. |
| 54 | Scraping every 5 s | 15 to 60 s, as usual | The tests should measure the failure and not the waiting time. It costs more memory and disk. |
| 55 | Memory: the request is above the highest use in all failure tests, the limit leaves clearly more room. CPU: the request is near normal use, the limit is generous | Guessing, or no limits | Too much CPU only makes a container slower. Too much memory gets it killed. Highest use in MiB: API 80, worker 58, checker 135, PostgreSQL 142, RabbitMQ 121, SeaweedFS 454, ledger 37, Grafana 447. Grafana had only 512 at first, which was too close. |
| 56 | The outbox is still sent only when the API starts | Sending it again every few seconds | Found by the test "Stop the queue": 122 paid orders waited until the API was restarted. It is a weakness of the app and not of the platform, so it is reported here and not hidden. |
