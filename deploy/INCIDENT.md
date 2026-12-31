# Incident report: the restore that looked successful

A planned exercise on the local kind cluster on 24 December 2026, with invented customers. All numbers were measured by
`deploy/failure_tests.py restore` ([raw data](results/failures.json), one run). Times count from the start of the restore.

## Summary

All of MedRoute's stores were destroyed and restored from a good backup. After 5.1 s every pod was ready, and all 240 requests that followed
succeeded. **The data was wrong: 317 records broke a correctness rule.** Kubernetes and the other two alerts showed no problem. Only
`DataIncorrect` fired, after 20.8 s. The repair step removed most of the damage, but 196 orders stay without their prescription.

![Every pod is ready, all requests work, and 317 records are wrong](results/restore-dashboard.jpg)

## Impact

| What was wrong after the restore | Records | Meaning for the customer |
|---|---|---|
| Orders without their prescription file | 122 | The pharmacy may not send the medicine |
| Completed orders without an invoice | 121 | No proof of the purchase |
| Payments without an order | 74 | The customer paid, and MedRoute does not know it |

Nobody was charged twice.

## Timeline

| Time | Event |
|---|---|
| before | 220 orders arrive in 55 s. The checker finds no broken rule |
| before | The backup saves files, then sensors 15 s later, then orders 15 s later. It is read back completely and counts as good |
| before | API and workers are stopped, all stores are wiped. The payment company is not affected |
| 0 s | The restore begins and needs 0.75 s |
| 5.1 s | 2 of 2 API pods and 2 of 2 workers are ready |
| 20.8 s | `DataIncorrect` fires |
| later | 80 new customers order. 240 of 240 requests work. 0 pods not ready, 0 restarts, 0 jobs waiting |
| at the end | The repair step makes 417 corrections in 4.2 s |

## Cause

The three stores were not saved at the same moment. The files are from 30 s before the orders, so orders exist whose files are missing. The payment
company was never restored, so it knows payments that came after the orders backup.

Each backup alone was fine, and every component worked. The mistake lies *between* the stores.

## Why the usual checks saw nothing

| Check | What it asks | Answer |
|---|---|---|
| Liveness | Does the process still move? | Yes |
| Readiness | Can the pod reach its stores? | Yes, and they answered with wrong data |
| `ApiFailing` | Do requests fail? | No |
| `JobsNotProcessed` | Does work pile up? | No |
| `DataIncorrect` | Do the records fit together? | **No** |

## Repair

SplitRestore rebuilt the missing orders from the payments and the invoices from the charges. It cannot rebuild a file that only the customer had. The 74
rebuilt orders have no prescription either, so 122 + 74 = 196 customers must upload it again.

## What we change

1. After every restore, open the app to customers only when `splitrestore_broken_rules` is 0. In this exercise it was opened too early.
2. Save all stores as close together as possible, files last, or pause writes for a moment. The course report compares such schedules.
3. Keep the backups outside the SeaweedFS that they protect. Not done yet.
4. The outbox sends forgotten jobs only when the API starts. In the test "Stop the queue", 122 paid orders waited until somebody restarted
   the API. It should also try again while it runs. Not done yet.
