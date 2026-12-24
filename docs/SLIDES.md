# Slides

## 1. SplitRestore
**Everything is green. Is it correct?**
- Testing a cloud app after a disaster
- BCSE408L Cloud Computing, Sarvesh Suhas Kute

## 2. The problem
- A cloud app keeps data in several stores
- Each store is backed up at a slightly different time
- After a restore, all services run, but the data can contradict itself
- Known as the BAC theorem (Pardon, Pautasso, Zimmermann, 2018): a backup of the whole app cannot keep both full availability and consistency. We measure the damage
- Example: "Box 18 is marked safe, but it overheated at 10:42."

## 3. The demo app: MedRoute
- Upload a prescription, pay, get medicine in a box with a temperature sensor
- Stores: orders, files, sensors, queue
- The payment company is external and survives
- *Picture: the architecture from the Overview page*

## 4. Four kinds of damage
| | |
|---|---|
| TORN | Two restored stores contradict each other |
| EXTERNAL | The app disagrees with the payment company |
| UNFINISHED | The queue message is gone, so work never ends |
| LOST | Data written after the backup is missing |

## 5. How it works
1. Record every write in an event log
2. Fast engine: test a backup plan in about 1 ms
3. Real engine: real backup, wipe, restore, restart
4. Let the app finish its work, then check nine rules
5. Explain every problem with its chain of events

## 6. Result: the gap matters
- No gap: no torn damage. Five minutes: median torn score 31.7
- Backup order matters: 61.5 for the worst order, 13.1 for the best
- *Picture: results/charts/e1_gap.png*

## 7. Result: finding the worst timing
- Tests needed to reach 95% of the worst case: AI-guided 22, guided 48, random usually never
- With many tests, guided search is just as good
- *Picture: results/charts/e2_search.png*

## 8. Result: a safer plan
- Orders, then sensors, then files, plus a repair step
- 50% less damage from broken rules on 30 unseen runs
- Backing up at the same instant is not enough: payments still have no order
- *Picture: results/charts/e3_schedules.png*

## 9. Two deployments, honest limits
- Public style: Lambda, DynamoDB, S3, SQS on a local emulator
- Private style: PostgreSQL, SeaweedFS, RabbitMQ, containers
- Fast and real engine agree on all 120 plans, record for record
- On Kubernetes: 35 workers killed, no order lost, 23 double charges without an idempotency key and 0 with it
- Local seconds are not AWS seconds. One app, simulated traffic, simulated customers

## 10. What to remember
- "Restored" is not the same as "correct"
- An outbox needs an idempotency key. A backup may be slow, but it must show one moment
- Test the data, not only the service
- Keep an independent witness, and repair after the restore
- Safer is not safe
