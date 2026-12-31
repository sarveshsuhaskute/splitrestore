# Measured failures

Written by `deploy/failure_tests.py`. Every number was measured on one laptop. It says how this setup behaves,
not how a real cluster would.

- Machine: Apple M3 Pro, 18 GB RAM, macOS 27.0
- Docker: Docker 29.6.2, 12 CPUs, 7.7 GiB, 13 containers running
- Kubernetes: v1.37.0 in kind, one node
- Load: 4 new customers per second (release: 2), three requests each
- App: 2 API pods, 2 workers, every write of a worker takes an invented 0.1 s
- Prometheus: scrape and evaluation every 5 s

| What we broke | Runs | Detected after | Detected by | Recovered after | Requests | Failed at first try | Lost after 3 more tries | Orders unfinished | Double charges |
|---|---|---|---|---|---|---|---|---|---|
| Nothing (control) | 1 | - | - | - | 360 | 0 | 0 | 0 | 0 |
| Kill one of two workers | 3 | 0.1 s | Kubernetes | 1.8 to 2.3 s | 900 | 0 | 0 | 0 | 0 |
| Kill one of two API pods under load | 3 | 0.1 s | Kubernetes | 2.6 to 2.7 s | 900 | 0 | 0 | 0 | 0 |
| Stop all workers | 1 | 53.5 s | JobsNotProcessed | 39.7 s | 720 | 0 | 0 | 0 | 0 |
| Stop the queue | 1 | 23.5 s | ApiFailing | 9.3 s until it runs. Data repaired in 27.0 s, nothing left wrong | 778 | 129 | 122 | 122 | 0 |
| Release a broken version | 1 | 61.3 s | Deployment status (progressDeadlineSeconds) | 0.1 s | 402 | 0 | 0 | 0 | 0 |
| Restore backups taken 15 s apart | 1 | 20.8 s | DataIncorrect | 5.1 s until it runs. Data repaired in 4.2 s, 196 records stay wrong | 240 | 0 | 0 | 0 | 0 |

*Detected* counts from the failure. *Recovered* counts from the failure for the two kill tests, and otherwise from the moment somebody
acted (started it again, rolled back, or began the restore). The last three columns are totals of all runs.

## Prediction and result

**Nothing (control)**

- Predicted: No failed request, no alert, no broken rule.
- Alerts that fired: none
- Broken rules afterwards: none

**Kill one of two workers**

- Predicted: A new pod within seconds. Its unfinished job goes back to the queue and runs again. No order is lost or charged twice. No alert.
- Alerts that fired: none
- Broken rules afterwards: none

**Kill one of two API pods under load**

- Predicted: The other pod keeps answering. Only requests inside the killed pod fail, and one more try succeeds. No alert.
- Alerts that fired: none
- Broken rules afterwards: none

**Stop all workers**

- Predicted: Customers notice nothing, no request fails. The queue grows, and JobsNotProcessed fires after about 45 s (12 s for 50 jobs + 30 s).
- Alerts that fired: JobsNotProcessed
- Broken rules afterwards: none

**Stop the queue**

- Predicted: Checkouts fail. ApiFailing fires after about 30 s. When the queue is back, all saved orders are completed.
- Alerts that fired: ApiFailing, DataIncorrect
- Broken rules afterwards: {"paid_order_is_finished": 122}
- After the repair (restart of the API, 27.0 s): no broken rule

**Release a broken version**

- Predicted: The new pod never becomes ready, so the old pods stay and no request fails. Kubernetes reports the failure after 60 s, but does not roll back by itself.
- Alerts that fired: none
- Broken rules afterwards: none
- What the broken pod answered: `503 {"detail":"OperationalError: connection failed: connection to server at \"10.244.0.17\", port 5432 failed: FATAL:  database \"medroute_ordres\" does not exist"}`

**Restore backups taken 15 s apart**

- Predicted: All pods are ready and all requests work, but orders without prescriptions and payments without orders exist. Only DataIncorrect fires.
- Alerts that fired: DataIncorrect
- Broken rules afterwards: {"order_has_prescription": 122, "completed_order_has_invoice": 121, "payment_has_order": 74}
- Health while the data was wrong: 0 pods not ready, 0 restarts, 0 targets down, 0 of 240 requests failed, 0 jobs waiting. Firing: DataIncorrect
- Broken rules before the disaster: none
- After the repair (SplitRestore's repair step, 417 corrections, 4.2 s): {"order_has_prescription": 196}
