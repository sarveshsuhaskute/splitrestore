# SplitRestore: testing whether a cloud app is still correct after a disaster

Sarvesh Suhas Kute, BCSE408L Cloud Computing, VIT

## Abstract

Cloud apps keep data in several stores that are backed up at slightly different times. After a disaster, each store can be restored successfully while the
stores contradict each other. SplitRestore measures this damage. It records every write of a demo app, rebuilds the state that any combination of backup times
would restore, lets the app finish its remaining work, and checks nine correctness rules. A fast in-memory engine tests a plan in about one millisecond. A real
engine confirms results with real backups, wipes and restores on two deployments: AWS-style services on a local emulator, and self-hosted open-source services.
Damage from timing gaps grew from zero without a gap to a median score of 31.7 with a five-minute gap. A search guided by a small machine-learning model
reached 95 percent of the worst case with a median of 22 tests, against 48 for guided local search. A recommended schedule with a repair step cut the damage from broken rules by
half on 30 unseen runs. Backing up all stores at the same instant removed contradictions between stores but did not reduce the damage from broken rules overall. An outbox or a queue backup without an
idempotency key made customers pay twice. Slow backups were harmless as long as each store gave a consistent snapshot, while naive page-by-page exports caused contradictions in every run.

## 1. Problem

A monitoring system asks: does the service answer? A customer asks: is my order correct? After a disaster these can have different answers.

MedRoute, the demo app, delivers medicine. If the orders database is restored from 10:41 and the sensor database from 10:44, a box that overheated at 10:42 has an alert
in one store and is marked safe in the other. Both services run. The medicine may be spoiled.

The project asks three questions. How much damage does a timing gap cause? Which timing is the worst? Which schedule is safer, and by how much?

**Out of scope:** app versions and releases, attacks and key theft, cost dashboards.

## 2. Related work

Every source below was opened on 24 December 2026.

| Source | What was read | Main point | What this project adds |
|---|---|---|---|
| G. Pardon, C. Pautasso, O. Zimmermann, "Consistent Disaster Recovery for Microservices: the BAC Theorem", *IEEE Cloud Computing* 5(1), 49-59, 2018, [doi:10.1109/MCC.2018.011791714](https://doi.org/10.1109/MCC.2018.011791714), [author's copy](http://www.pautasso.org/biblio-pdf/bac-theorem.pdf) | Full text, in the author's copy. The publisher's version is behind a paywall | A backup of a whole microservice app cannot keep both full availability and consistency. Independent backups lead to broken links, orphan state and missing state after a restore. The argument is an informal proof, and the paper reports no measurements | Measures how much of this damage a concrete timing causes, searches for the worst timing, and compares schedules. See section 2.1 |
| M. Manouvrier, C. Pautasso, M. Rukoz, "Microservice Disaster Crash Recovery: A Weak Global Referential Integrity Management", ICCS 2020, [doi:10.1007/978-3-030-50417-5_36](https://doi.org/10.1007/978-3-030-50417-5_36), [open copy](https://pmc.ncbi.nlm.nih.gov/articles/PMC7302836/) | Full text (abstract, related work, conclusion in detail) | Services keep cached copies of the records they refer to. After one service crashes, its old backup is merged with newer copies from the others | Here all stores are lost together, so no cached copy survives. The surviving witness is an external payment ledger. Timing, queues and double charges are included |
| P. Eberlein, V. Driesen (SAP SE), "Consistent restore across microservice persistencies", US patent 12,423,185 B2, granted 23 September 2025, [Google Patents](https://patents.google.com/patent/US12423185B2/en) | Abstract, summary and first claims | After a disruptive event, record identifiers are matched across the tables of apps and microservices, and records are deleted or regenerated until they agree | That method repairs data after a restore. This project measures damage for chosen timings before a disaster happens, searches for the worst one, and compares schedules on unseen runs |
| AWS, "Restore testing", *AWS Backup Developer Guide*, [documentation](https://docs.aws.amazon.com/aws-backup/latest/devguide/restore-testing.html) | The page | Runs restore jobs on a schedule, measures their duration, and offers an optional validation step that the customer supplies | Supplies such a validation for one app: rules that cover several stores, with explanations |

No source listed for this project remained unopened.

This project does not claim to be the first to study the problem. Its contribution is a working combination: event-log replay of any backup timing, a separation of
timing damage from lost data and lost messages, a search for the worst timing, and a test of the recommended schedule on separate runs.

### 2.1 The BAC theorem and our results

The paper describes the problem in general. Our experiments show several of its points in numbers.

| In the paper | In MedRoute | What we measured |
|---|---|---|
| **Broken link**: a restored record points to something that is gone | An order without its prescription, a completed order without its invoice | TORN |
| **Orphan state**: a restored record that nothing refers to any more | An invoice without an order | TORN |
| **Missing state**: one service does not know what a related service already did | An overheating alert, but the box is still marked safe | TORN, or UNFINISHED if the message was lost |
| Bringing an old service up to date can repeat events and cause side effects | A restored queue message charges the customer again | EXTERNAL, rule `charged_once` |
| Consistency needs a phase without updates | The write pause | E3: the pause works only if it lasts until the last backup has started |
| Going back to the oldest backup gives consistency but loses more data | All stores at the instant at which the backup round starts | E3: torn damage falls from 11.0 to 0.0, but the total score rises from 286.0 to 329.7 |
| Repair by asking an authoritative source for the missed events | The repair step, with the payment ledger as the source | E3: the largest improvement |

Two points go beyond the paper. It does not treat a partner outside the app that was never restored, which is our EXTERNAL category. It also gives no way to tell damage from a timing gap apart from
work that was lost with a queue message, which is our difference between TORN and UNFINISHED.

The paper also says that the snapshots do not have to be taken at the same time, as long as the state of the whole app was consistent. This explains why a good backup order already helps in E1.

## 3. Architecture

```
customers, sensors --> app API --> orders, files, sensors, queue --> order worker
                          |              |                             |
                          v              v                             v
                   payment company    backups                   payment company
                   (never wiped)      (one time per store)
```

| Role | Public style | Private style |
|---|---|---|
| Orders, box status, sensor readings, alerts | DynamoDB | PostgreSQL |
| Prescriptions, invoices | S3 | SeaweedFS |
| Queue | SQS | RabbitMQ |
| App | Lambda (ARM64 containers) | API container and two worker containers |
| Connections | HTTP inside the local network | TLS only, with an own certificate authority |
| Payment ledger | Separate service with its own volume | The same |

Both versions run the same business logic from [handlers.py](../medroute/handlers.py). The simulator and the fast engine run it too, so an engine
disagreement cannot come from two different versions of the logic. All AWS services run on the Floci emulator. A smoke test
([smoke_emulator.py](../scripts/smoke_emulator.py)) proved each one before it was used.

## 4. Method

### 4.1 Event log
Every committed write has a sequence number, virtual time, store, key, operation, value and the write that caused it. Traffic comes from a seeded generator with a
virtual clock. The same seed always gives the same log.

The app has two protections that are off by default. The **idempotency key** makes the payment company refuse a second charge for the same job. The **outbox** saves a note about each job in the same transaction as the data and keeps it until the job is
done. When the app starts, open notes are queued again. Switching them on does not change any other write, so runs with and without them can be compared directly.

### 4.2 Backup plan
A plan gives orders, files and sensors one backup time each. The queue is normally not backed up. A plan can include a write pause, a queue backup and a repair step.

### 4.3 What counts as damage
The restored app first finishes all remaining work. Only then are the rules in [rules.yaml](../config/rules.yaml) checked. A run without a disaster is checked in the same way and must report zero.

| Category | Meaning | How it is recognised |
|---|---|---|
| TORN | Two restored stores contradict each other | The missing write happened before one of the two backups |
| UNFINISHED | Work can never end | The missing write came after both backups, and the queue message that would have caused it is gone |
| EXTERNAL | The app disagrees with the payment company | A rule about the ledger is broken |
| LOST | Data written after the backup is missing | The record existed before the disaster and no other problem already names it |

Each rule has a severity from 1 to 5. The damage score is the severity-weighted count. Raw counts are always shown with it.

**Broken-rule score.** Schedules are compared by the score of all broken rules, whatever their category. Records that are simply gone are left out, because they depend on
the age of the backup and not on the schedule. An earlier version of this measure used only torn, external and unfinished damage. It gave the recommended plan a perfect zero, because orders that were
rebuilt without a prescription were labelled LOST. The measure was changed because it flattered the result.

### 4.4 Two engines and a live mode
The **fast engine** rebuilds the restored state from the log in memory. The **real engine** loads the running stores to the chosen points, takes real backups, wipes everything, restores, restarts the app and
checks it. It then compares every record in every store with the fast engine. **Live mode** sends the traffic to the running app and takes the backups meanwhile.

### 4.5 Search
Damage changes only when something is written, so only event boundaries are tested. The first and last backup may be at most three minutes apart. Four methods are compared: exhaustive (small runs only), random,
guided local search with restarts, and AI-guided. Every method may test the same number of plans. The default goal is torn damage. For total damage the worst plan is trivial: back up as early as possible, because an old backup loses more.

### 4.6 Risk model
Four gradient-boosting models (scikit-learn) predict the score of each category from 23 numbers, such as the gap between two backups and the number of orders written inside it. Computing them needs no
restore. Training used 60 simulated runs and testing 20 other runs. No run appears in both.

<!-- table:model -->
| Measure | Value |
|---|---|
| train runs | 60 |
| test runs | 20 |
| train plans | 4800 |
| test plans | 1600 |
| r2 total | 0.999 |
| r2 torn | 0.965 |
| mean absolute error total | 2.062 |
| median damage total | 76.000 |
| median rank correlation within run total | 0.997 |
| median rank correlation within run torn | 0.907 |
| train seeds | [10000, 10059] |
| test seeds | [20000, 20019] |
<!-- /table -->

The high R² of the total is less impressive than it looks. Lost data dominates the total and grows directly with backup age. Torn damage is harder to rank within one run (rank correlation 0.91).

### 4.7 Safer schedule
504 schedules were compared on 20 tuning runs: six backup orders, three step sizes, seven pause lengths, with and without repair and queue backup. The winner was then tested on 30 other runs. The repair step uses only surviving
records. It rebuilds missing orders from the ledger, reuses existing charges instead of charging again, and checks all readings again.

## 5. Results

Values are medians with the middle half of the runs in brackets, unless stated otherwise.

### E1. How does damage change with the gap?

![Torn damage against gap](../results/charts/e1_gap.png)

All backups end at the same moment and the first one starts earlier by the gap. 24 runs, six backup orders.

<!-- table:e1 -->
| Gap (s) | Torn problems | Torn score | External score | Unfinished score | Lost score | Total score |
|---|---|---|---|---|---|---|
| 0 | 0.0 (0.0 to 0.0) | 0.0 (0.0 to 0.0) | 71.2 (46.2 to 78.4) | 2.2 (1.4 to 3.1) | 185.9 (148.8 to 209.1) | 262.0 (188.2 to 292.4) |
| 15 | 0.2 (0.1 to 0.3) | 0.7 (0.4 to 1.0) | 72.3 (47.7 to 80.0) | 2.5 (1.7 to 3.1) | 188.4 (151.5 to 212.8) | 266.1 (196.6 to 299.7) |
| 30 | 0.5 (0.5 to 0.8) | 1.8 (1.5 to 2.3) | 73.3 (49.9 to 81.0) | 2.5 (1.9 to 3.1) | 190.9 (154.9 to 216.6) | 270.1 (203.8 to 306.3) |
| 60 | 1.4 (1.1 to 1.7) | 4.4 (3.6 to 5.4) | 74.8 (53.0 to 85.3) | 2.7 (1.8 to 3.3) | 196.4 (162.4 to 223.0) | 279.6 (217.1 to 318.6) |
| 90 | 2.1 (1.8 to 2.8) | 6.8 (5.9 to 9.0) | 76.9 (55.2 to 87.9) | 2.4 (1.7 to 2.8) | 201.0 (169.8 to 229.2) | 289.2 (229.7 to 329.6) |
| 120 | 3.1 (2.8 to 3.5) | 10.2 (9.1 to 11.5) | 80.0 (57.0 to 90.9) | 2.2 (1.5 to 3.5) | 206.5 (176.6 to 234.1) | 298.1 (245.0 to 339.2) |
| 180 | 5.0 (4.6 to 5.9) | 16.9 (14.9 to 19.4) | 86.5 (63.5 to 95.9) | 2.4 (2.0 to 2.8) | 215.6 (188.6 to 244.0) | 316.4 (265.9 to 360.5) |
| 240 | 7.4 (6.4 to 8.5) | 24.9 (21.1 to 28.0) | 90.2 (68.8 to 101.5) | 2.3 (1.4 to 2.8) | 224.4 (197.9 to 252.5) | 338.5 (286.5 to 383.6) |
| 300 | 9.4 (7.9 to 10.8) | 31.7 (26.1 to 36.5) | 94.4 (72.6 to 106.2) | 2.2 (1.7 to 2.6) | 233.0 (205.9 to 262.1) | 360.6 (308.2 to 406.2) |
<!-- /table -->

Without a gap there is no torn damage in any run. It then grows faster than the gap: 60 seconds give a median score of 4.4 and 300 seconds give 31.7. The order matters as much as the gap:

<!-- table:e1_orders -->
| Backup order | Torn score at 60 s | at 180 s | at 300 s |
|---|---|---|---|
| files > sensors > orders | 8.5 (6.2 to 10.7) | 35.8 (30.2 to 39.8) | 61.5 (54.6 to 72.8) |
| orders > sensors > files | 5.2 (4.1 to 6.8) | 19.0 (16.5 to 22.1) | 33.6 (27.4 to 36.1) |
| files > orders > sensors | 4.0 (2.1 to 4.7) | 14.1 (12.9 to 18.1) | 31.4 (24.6 to 38.1) |
| sensors > files > orders | 3.8 (3.2 to 4.8) | 13.1 (11.6 to 19.5) | 28.1 (24.2 to 31.4) |
| orders > files > sensors | 2.1 (0.8 to 3.8) | 10.9 (9.0 to 14.1) | 21.0 (15.5 to 24.6) |
| sensors > orders > files | 2.2 (0.8 to 3.0) | 7.5 (6.8 to 9.2) | 13.1 (12.0 to 15.2) |
<!-- /table -->

Backing up files first and orders last is the worst order, because the restored orders point to files that the older files backup does not have.

### E2. Which search needs the fewest tests?

![Search methods](../results/charts/e2_search.png)

20 runs per setting. On small runs the correct answer is known from exhaustive search (median 3,831 plans). On normal runs, results are compared with the best plan that any method found, so the true worst case may be higher.

<!-- table:e2 -->
| Runs | Method | 10 tests | 25 tests | 50 tests | 100 tests | End | Runs reaching 95% | Median tests to 95% | Seconds |
|---|---|---|---|---|---|---|---|---|---|
| Small runs, torn damage | AI-guided | 78% | 93% | 96% | 99% | 99.8% | 20 of 20 | 22 | 0.87 |
| Small runs, torn damage | AI ranking only | 78% | 78% | 78% | 80% | 79.6% | 4 of 20 | not reached in most runs | 0.15 |
| Small runs, torn damage | Guided | 50% | 78% | 91% | 98% | 99.4% | 19 of 20 | 48 | 0.13 |
| Small runs, torn damage | Random | 45% | 53% | 66% | 73% | 80.4% | 3 of 20 | not reached in most runs | 0.12 |
| Small runs, total damage | AI-guided | 91% | 100% | 100% | 100% | 100.0% | 20 of 20 | 21 | 1.02 |
| Small runs, total damage | AI ranking only | 91% | 91% | 91% | 92% | 92.2% | 6 of 20 | not reached in most runs | 0.19 |
| Small runs, total damage | Guided | 71% | 94% | 99% | 100% | 100.0% | 20 of 20 | 25.5 | 0.13 |
| Small runs, total damage | Random | 69% | 76% | 80% | 87% | 89.9% | 6 of 20 | not reached in most runs | 0.13 |
| Normal runs, torn damage | AI-guided | 83% | 83% | 95% | 97% | 98.9% | 18 of 20 | 48.5 | 1.79 |
| Normal runs, torn damage | AI ranking only | 83% | 83% | 83% | 83% | 82.5% | 1 of 20 | not reached in most runs | 1.37 |
| Normal runs, torn damage | Guided | 34% | 67% | 80% | 86% | 99.4% | 20 of 20 | 99.5 | 1.38 |
| Normal runs, torn damage | Random | 39% | 52% | 58% | 70% | 80.8% | 0 of 20 | not reached in most runs | 1.41 |
<!-- /table -->

- **AI helps when tests are few.** For torn damage on small runs, AI-guided search reached 95 percent of the worst case with 22 tests (median) and guided search with 48. On normal runs it was 48.5 against 99.5.
- **AI does not help when tests are plentiful.** On normal runs guided search ended at 99.4 percent and AI-guided search at 98.9 percent.
- **The model alone is not enough.** Testing only its highest-ranked plans stopped near 80 percent, about as good as random search in the end.
- **A plan test is cheap here.** AI-guided search needs five to eight times as many seconds per run on small logs, although it needs fewer tests. Its advantage matters when a test is expensive, as with the real engine.

### E3. How much does the recommended plan help?

Recommended: **orders, then sensors, then files, 60 seconds apart, with a repair step after the restore.**

![Schedules on unseen runs](../results/charts/e3_schedules.png)

<!-- table:e3 -->
| Schedule | Details | Broken-rule score | Mean | Broken rules | Orders without prescription | Torn | External | Unfinished | Total score | Delayed writes |
|---|---|---|---|---|---|---|---|---|---|---|
| Alphabetical order | files > orders > sensors, 60 s apart | 91.2 (77.1 to 109.9) | 92.6 | 19.2 (16.4 to 23.6) | 0.3 (0.3 to 0.7) | 11.0 (8.0 to 13.2) | 79.2 (64.2 to 92.9) | 3.2 (2.0 to 4.2) | 286.0 (235.2 to 346.8) | 0 |
| Files first, orders last | files > sensors > orders, 60 s apart | 90.7 (76.7 to 107.3) | 94.0 | 20.8 (17.2 to 24.0) | 2.3 (1.7 to 2.6) | 21.5 (17.3 to 27.1) | 69.2 (53.8 to 78.3) | 2.8 (1.2 to 4.0) | 298.0 (243.1 to 359.2) | 0 |
| All at the same instant (ideal) | all at once | 90.5 (75.8 to 109.2) | 93.5 | 18.2 (15.2 to 22.5) | 0.0 (0.0 to 0.0) | 0.0 (0.0 to 0.0) | 88.3 (74.2 to 103.3) | 3.0 (1.2 to 4.5) | 329.7 (273.2 to 394.2) | 0 |
| Random order, one after another | average over all six orders, 60 s apart | 91.4 (76.3 to 108.8) | 93.3 | 19.4 (16.4 to 23.4) | 0.5 (0.4 to 0.6) | 10.7 (7.7 to 13.8) | 78.3 (64.4 to 90.8) | 3.2 (2.0 to 3.7) | 299.6 (245.2 to 359.4) | 0 |
| Best without repair | sensors > files > orders, 60 s apart | 79.3 (65.2 to 93.3) | 79.5 | 16.8 (14.2 to 20.0) | 0.3 (0.3 to 0.7) | 8.2 (6.7 to 9.6) | 69.2 (53.8 to 78.3) | 2.7 (1.0 to 4.0) | 303.8 (248.0 to 355.3) | 0 |
| Recommended | orders > sensors > files, 60 s apart, repair step | 44.7 (33.7 to 57.0) | 46.7 | 11.2 (8.4 to 14.2) | 11.2 (8.4 to 14.2) | 0.0 (0.0 to 0.0) | 0.0 (0.0 to 0.0) | 0.0 (0.0 to 0.0) | 201.3 (158.6 to 232.4) | 0 |
<!-- /table -->

The mean broken-rule score falls from 92.6 for the best simple baseline to 46.7, which is 50 percent less, and it is lower in all 30 runs. More than half of the improvement comes from the repair step: the alphabetical order with repair scores 64.3. The better order brings the rest. Everything that remains is one problem: orders that were rebuilt from the ledger but have no prescription file (median 11.2 per run, up to 21).

**Backing up at the same instant is not enough.** It removes all torn damage, but the broken-rule score stays the same (90.5 against 91.2). The backup point of the orders moves earlier, so more payments have no order.

![Write pause](../results/charts/e3_pause.png)

<!-- table:e3_pause -->
| Pause (s) | Repair | Torn | External | Unfinished | Broken-rule score | Total score | Delayed writes |
|---|---|---|---|---|---|---|---|
| 0 | no | 10.5 | 78.8 | 3.3 | 92.6 | 289.5 | 0 |
| 0 | yes | 8.4 | 0.0 | 0.0 | 64.3 | 198.5 | 0 |
| 30 | no | 10.5 | 78.8 | 3.3 | 92.6 | 289.5 | 19 |
| 30 | yes | 8.4 | 0.0 | 0.0 | 64.3 | 198.5 | 19 |
| 60 | no | 10.5 | 78.8 | 3.3 | 92.6 | 289.5 | 39 |
| 60 | yes | 8.4 | 0.0 | 0.0 | 64.3 | 198.5 | 39 |
| 90 | no | 3.1 | 90.5 | 3.1 | 96.6 | 299.2 | 58 |
| 90 | yes | 0.0 | 0.0 | 0.0 | 64.3 | 198.5 | 58 |
| 120 | no | 3.1 | 90.5 | 3.1 | 96.6 | 299.2 | 77 |
| 120 | yes | 0.0 | 0.0 | 0.0 | 64.3 | 198.5 | 77 |
| 150 | no | 0.0 | 90.5 | 3.0 | 93.5 | 335.4 | 95 |
| 150 | yes | 0.0 | 0.0 | 0.0 | 64.3 | 237.9 | 95 |
| 180 | no | 0.0 | 90.5 | 3.0 | 93.5 | 335.4 | 116 |
| 180 | yes | 0.0 | 0.0 | 0.0 | 64.3 | 237.9 | 116 |
<!-- /table -->

These are means for the alphabetical order. A pause works only if it lasts until the last backup has started. It then removes torn damage and costs delayed writes, but it does not reduce external damage. With the repair step, a pause changes nothing in the broken-rule score.

### E4. Do the fast and the real engine agree?

<!-- table:e4 -->
| Deployment | Plans on real stores | Seeds | Identical to the fast engine | Agreement |
|---|---|---|---|---|
| public | 60 | 20 | 60 | 100% |
| private | 60 | 20 | 60 | 100% |
<!-- /table -->

Each of the 20 seeds was run with three plans per deployment. The first plan is random. The second also uses a queue backup, a repair step or a write pause. The third runs the app with idempotency key and outbox. After every
restore, all records in all stores were compared, not only the scores. **No disagreement was found.** Earlier runs during development also agreed. The problems found on the way concerned speed, start-up order and clocks, not different results. They are listed in [DECISIONS.md](../DECISIONS.md).

This agreement has a limit. In this experiment the stores are loaded exactly to the chosen point and then backed up, so the backup really is an instant copy. Live mode drops this assumption.

### E5. Public against private

![Recovery time](../results/charts/e5_recovery.png)

<!-- table:e5 -->
| Step (real seconds) | public | private |
|---|---|---|
| Whole recovery | 2.17 (1.83 to 3.24) | 2.04 (1.97 to 2.12) |
| Restore all stores | 0.07 (0.06 to 0.08) | 0.08 (0.07 to 0.09) |
| Repair step (only plans with repair) | 0.32 (0.31 to 0.34) | 0.13 (0.11 to 0.14) |
| Restart the app | 1.57 (1.52 to 2.38) | 1.62 (1.60 to 1.70) |
| Finish remaining work | 0.22 (0.21 to 0.23) | 0.29 (0.28 to 0.29) |
<!-- /table -->

Both versions gave exactly the same damage for the same plan, because they share the business logic and the engine controls the backup points. The recovery times are close, and restarting the app takes most of the time in both.
Backups of files, queue and PostgreSQL are encrypted (AES-256-GCM) before they are stored, which is included in these times. A changed backup is refused at restore. Restoring takes well under a second because the stores are tiny. In a real cloud with large stores, restoring would dominate. Each deployment was measured while the other one was stopped.

**These times were measured on one laptop with an emulator. They do not represent the performance of real AWS.**

### Live mode: real backups are not instant

<!-- table:live -->
| Deployment | Live runs | Same problems as at backup start | Same as at backup end | Records differing from start | Records differing from end | Largest score difference from start | Real total score | Files backup (s) | Writes during files backup |
|---|---|---|---|---|---|---|---|---|---|
| public | 20 | 18 | 1 | 0.0 (0.0 to 0.0) | 3.0 (3.0 to 4.2) | 1 | 522 (476 to 594) | 0.12 (0.11 to 0.13) | 21.0 (17.8 to 24.2) |
| private | 20 | 7 | 4 | 1.0 (0.0 to 1.0) | 1.0 (1.0 to 2.0) | 10 | 502 (449 to 580) | 0.18 (0.16 to 0.20) | 8.0 (2.0 to 13.2) |
<!-- /table -->

Customers kept writing during the backups, 40 times faster than real time. The fast engine was asked twice: once as if every backup had happened at its start, and once at its end. The prediction for the start was the better one. In some runs it found exactly the same problems as the real restore.
In the others a few records differed, and the total score differed by a few points out of about 500 to 600 (see the table). These numbers depend on the machine and change a little from run to run.

### E6. Do the conclusions hold in other settings?

20 runs per setting, 100 tests per search.

<!-- table:e6 -->
| Traffic | Severity weights | Torn damage grows with the gap | Recommended plan beats every baseline | Reduction of the mean | Guided search better / equal / worse than random |
|---|---|---|---|---|---|
| low | default | yes | yes | 46% | 18 / 2 / 0 |
| normal | default | yes | yes | 48% | 19 / 0 / 1 |
| high | default | yes | yes | 49% | 15 / 0 / 5 |
| normal | all equal | yes | yes | 39% | 18 / 0 / 2 |
| normal | patient safety first | yes | yes | 46% | 18 / 0 / 2 |
| normal | money first | yes | yes | 94% | 18 / 0 / 2 |
<!-- /table -->

The three conclusions hold in all six settings, but their size changes. With equal weights the recommended plan reduces the mean by 39 percent, and with weights that put money first by 94 percent. Guided search is not better in every single run: with high traffic, random search won in 5 of 20 runs.

### E7. Do the standard fixes help?

![Standard fixes](../results/charts/e7_fixes.png)

30 runs that were not used anywhere else, four disasters per run, two backup orders. The numbers are means.

<!-- table:e7 -->
| Backup order | Protection | Broken-rule score (mean) | Torn | External | Unfinished | Double charges | Stuck orders | Rebuilt orders without a name |
|---|---|---|---|---|---|---|---|---|
| files first | No protection | 79.3 | 17.5 | 59.4 | 2.5 | 0.00 | 0.56 | 0.00 |
| files first | Idempotency key | 79.3 | 17.5 | 59.4 | 2.5 | 0.00 | 0.56 | 0.00 |
| files first | Outbox | 79.6 | 17.5 | 62.2 | 0.0 | 0.56 | 0.00 | 0.00 |
| files first | Queue backup | 80.4 | 17.5 | 62.1 | 0.8 | 0.55 | 0.01 | 0.00 |
| files first | Outbox and idempotency key | 76.9 | 17.5 | 59.4 | 0.0 | 0.00 | 0.00 | 0.00 |
| files first | Repair step, ledger stores little | 54.9 | 13.3 | 0.0 | 0.0 | 0.00 | 0.00 | 11.88 |
| files first | Repair step | 54.9 | 13.3 | 0.0 | 0.0 | 0.00 | 0.00 | 0.00 |
| files first | All three | 54.9 | 13.3 | 0.0 | 0.0 | 0.00 | 0.00 | 0.00 |
| recommended order | No protection | 88.6 | 9.8 | 76.5 | 2.3 | 0.00 | 0.51 | 0.00 |
| recommended order | Idempotency key | 88.6 | 9.8 | 76.5 | 2.3 | 0.00 | 0.51 | 0.00 |
| recommended order | Outbox | 86.2 | 9.7 | 76.5 | 0.0 | 0.00 | 0.00 | 0.00 |
| recommended order | Queue backup | 86.9 | 9.5 | 76.5 | 0.9 | 0.00 | 0.04 | 0.00 |
| recommended order | Outbox and idempotency key | 86.2 | 9.7 | 76.5 | 0.0 | 0.00 | 0.00 | 0.00 |
| recommended order | Repair step, ledger stores little | 41.6 | 0.0 | 0.0 | 0.0 | 0.00 | 0.00 | 15.29 |
| recommended order | Repair step | 41.6 | 0.0 | 0.0 | 0.0 | 0.00 | 0.00 | 0.00 |
| recommended order | All three | 41.6 | 0.0 | 0.0 | 0.0 | 0.00 | 0.00 | 0.00 |
<!-- /table -->

- **An outbox alone makes the app charge twice.** It brings back forgotten work, and the worker cannot see that the money was already taken. With files backed up first this happens about once in two disasters. Backing up the queue has the same effect. With the idempotency key it never happened.
- **Both fixes together remove unfinished work and double charges, but little else.** The score falls from 79.3 to 76.9. Most damage is payments without an order, and no app can remember an order that is in no backup.
- **The repair step helps most, because it asks somebody who remembers.** The score falls to 54.9, and to 41.6 with the recommended order.
- **The rules overlook a cost.** If the payment company stores only order number and amount, the score after repair is the same, but about 12 to 15 rebuilt orders per disaster do not say who ordered. This is a warning about rules in general: they find only what they describe.

### E8. Does a slow backup cause more damage?

An earlier version of this report said that the difference would grow with large stores, where a copy takes minutes. **That was a guess, and the experiment shows it was wrong.** Here all three backups start at the same moment under live traffic and are slowed down on purpose. A *snapshot* uses the
store's own consistent backup. A *naive export* reads the rows page by page, as many home-made scripts do.

<!-- table:e8 -->
| Deployment | Backup | Runs | Longest backup (s) | Writes meanwhile | Torn problems | Broken rules | Broken rules predicted |
|---|---|---|---|---|---|---|---|
| public | snapshot, 1 s | 8 | 1.0 (1.0 to 1.0) | 66 (62 to 73) | 0.0 (0.0 to 0.0) | 47.5 (46.0 to 48.2) | 47.5 (46.0 to 48.2) |
| public | snapshot, 6 s | 8 | 6.0 (6.0 to 6.0) | 390 (354 to 400) | 0.0 (0.0 to 0.0) | 47.5 (45.2 to 48.2) | 47.5 (45.2 to 48.2) |
| public | naive export, 6 s | 8 | 6.0 (6.0 to 6.0) | 390 (355 to 404) | 14.5 (12.5 to 15.5) | 54.0 (51.0 to 57.5) | 47.5 (46.0 to 48.2) |
| private | snapshot, 1 s | 8 | 1.0 (1.0 to 1.0) | 75 (64 to 84) | 0.0 (0.0 to 0.0) | 45.5 (42.2 to 48.0) | 45.5 (42.2 to 48.0) |
| private | snapshot, 6 s | 8 | 6.0 (6.0 to 6.0) | 400 (361 to 428) | 0.0 (0.0 to 0.0) | 45.5 (42.2 to 48.0) | 45.5 (42.2 to 48.0) |
| private | naive export, 6 s | 8 | 6.0 (6.0 to 6.0) | 400 (361 to 429) | 34.0 (30.8 to 39.0) | 61.0 (55.0 to 63.5) | 45.5 (42.2 to 48.0) |
<!-- /table -->

- **A slow snapshot is harmless.** It caused no torn problem in any of the 32 runs, although customers made hundreds of writes meanwhile. Its content is fixed at the start, however long the copy takes.
- **A naive export of the same length caused torn problems in all 16 runs.** Early pages are older than late pages, so the export contradicts the files and even itself.
- PostgreSQL suffers more than DynamoDB here. The export reads the tables one after the other, so the late tables are much newer than the early ones.

What matters is therefore not how long a backup takes but whether it shows one moment. A store without consistent snapshots should be paused or read from a frozen copy.

### E9. Scaling and failover on Kubernetes

![Kubernetes](../results/charts/e9_kubernetes.png)

The private app ran on a real one-node Kubernetes cluster (k3s in Docker). The stores stayed where they were. Every write of a worker was slowed down by 0.15 s to stand for a slow payment company. This value is invented.

<!-- table:e9_scaling -->
| Worker pods | Seconds | Speed-up | Broken rules |
|---|---|---|---|
| 1 | 38.3 (38.0 to 38.7) | 1.0x | 0 |
| 2 | 19.2 (18.9 to 19.5) | 2.0x | 0 |
| 4 | 9.6 (9.6 to 9.7) | 4.0x | 0 |
| 8 | 4.8 (4.8 to 4.8) | 7.9x | 0 |
<!-- /table -->

Eight workers finish the waiting orders eight times faster than one. This is so regular because the invented delay dominates. It shows that the queue shares out the work well. It does not show how many workers the stores could serve. No rule was broken in any run.

<!-- table:e9_failover -->
| Idempotency key | Runs | Pods killed | Orders finished | Double charges | Other broken rules | Seconds |
|---|---|---|---|---|---|---|
| off | 5 | 35 | 800 of 800 | 14 | 0 | 17.3 (17.3 to 17.7) |
| on | 5 | 35 | 800 of 800 | 0 | 0 | 17.1 (16.9 to 17.4) |
<!-- /table -->

During the work, one of four workers was killed every two seconds. Kubernetes replaced it and RabbitMQ delivered its message again, so **no order was lost**. Without the idempotency key, 14 customers were charged twice. With the key, none were. The same weakness as after a restore therefore
also appears after an ordinary crash.

<!-- table:e9_autoscaling -->
| Seconds of load | API pods | Requests per second | Median response (ms) |
|---|---|---|---|
| 10 | 1 | 416 | 81 |
| 20 | 1 | 397 | 82 |
| 30 | 1 | 394 | 83 |
| 40 | 4 | 954 | 4 |
| 50 | 4 | 1284 | 3 |
| 60 | 4 | 1228 | 3 |
| 70 | 4 | 1225 | 3 |
| 80 | 4 | 1152 | 4 |
| 90 | 4 | 1179 | 6 |
| 100 | 4 | 1306 | 3 |
<!-- /table -->

24 clients sent requests without a pause. The autoscaler went from one to four API pods after about 30 seconds. Throughput roughly tripled, and no request failed. All pods share one laptop, so more pods would not help for ever.

**Scaling first broke the database.** In an earlier run, 879 requests failed as soon as the new pods started. Each pod opened 24 database connections, so four pods needed 96 of the 100 that PostgreSQL allows. The log showed 887 refused connections. A first repetition had shown no error, only because fewer other
connections were open at that moment. Now each pod may use 12 connections, and the busiest moment needed 50. A test checks this limit.

## 6. Limitations

- **One demo app with invented traffic.** Other apps have other dependencies. The numbers do not transfer. The method may.
- **An emulator is not AWS.** Service behaviour was tested only as far as this project uses it. Real restores take much longer.
- **The disaster happens when the app is idle.** Killed workers are studied in E9, but not a disaster in the middle of a request.
- **The app has a weakness on purpose.** By default it charges without an idempotency key. E7 and E9 show the results with the key.
- **The repair depends on the payment company.** It works fully only because the ledger stores the customer and box of each payment. E7 shows what is missing otherwise.
- **A backup can fall between two steps of one request.** An order can be saved without its queue message. Aligned backups do not prevent this. The outbox does.
- **The rules find only what they describe.** Zero problems means that no rule is broken. It does not prove that the data is right.
- **Live event order.** A write is recorded just after it is committed, so two writes within a few milliseconds may be recorded in the wrong order.
- **One cluster node, tiny stores.** The stores themselves have no replicas. A lost disk is therefore always a disaster here.
- **Slow backups were made slow on purpose.** The stores hold hundreds of records, not millions.
- **Severities are a judgement.** E6 tests other weights, but not every possible choice.
- **Timings were taken on a busy laptop.** Other programs used most of the memory. The load is recorded with each run in `results/raw`.

## 7. Extras

- **CloudSim Plus** ([code](../extras/cloudsim/src/main/java/splitrestore/RecoverySimulation.java)): with assumed values (200 GB of backups, 100 MB/s per VM, 1,000 MB/s for the whole backup storage, 60 s to start a VM, 60 s for a final check), recovery takes 36.5 minutes with 1 VM and 5.5 minutes with 10 VMs. More VMs bring nothing, because the backup storage is then the bottleneck, but 32 VMs use three times as many VM hours. The results differ from the same model written as a formula by less than 5 percent. [Chart](../results/extras/cloudsim.png), [numbers](../results/extras/cloudsim.csv).
- **Linux VM snapshot** ([guide](../extras/vm-snapshot/README.md)): run once on this Mac with Lima. A Debian ARM64 VM was cloned, its data destroyed and the clone restored in 11.8 s with an identical checksum. Both folders came back at the same instant, and the order written after the snapshot was lost, as expected. [Output](../results/extras/vm_snapshot.txt).
- **OpenStack**: a [mapping](OPENSTACK_MAP.md) only. OpenStack was not installed.
- **Real AWS**: a [guide](AWS_DEPLOYMENT_GUIDE.md) only. Nothing was deployed.

## 8. Conclusion

A restored app can be fully available and still wrong. In this app, damage from timing gaps grows with the gap and depends strongly on the backup order. Taking all backups at the same instant removes contradictions between
stores, but not the disagreement with the outside world. The largest improvement came from a repair step that uses an independent witness, the payment ledger. The textbook fixes prevent double charges and stuck orders, but only together, and they cannot bring back lost orders. A backup may be slow, but it must show one moment. The recommended plan halves the damage from broken rules on unseen runs. It is safer, but it is not safe in all cases.

## Reproduce

`make experiments` runs everything and rewrites the charts and the tables in this report. E1, E2, E3, E6 and E7 give the same numbers every time, except for the seconds. E4, E5, E8, E9 and live mode depend on the machine.
