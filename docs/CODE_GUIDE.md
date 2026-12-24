# Guide through the code

Read this with the files open. If you can explain the three main files and answer the questions at the end without notes, you can defend the project.

## The order in which to read

| Step | File | Time | What you should be able to say afterwards |
|---|---|---|---|
| 1 | [handlers.py](../medroute/handlers.py) | 30 min | What the app writes, in which order, and where it can be interrupted |
| 2 | [fast_engine.py](../splitrestore/fast_engine.py) | 20 min | How a restore is imitated without any database |
| 3 | [rules.yaml](../config/rules.yaml) and [damage.py](../splitrestore/damage.py) | 40 min | What counts as damage and how TORN, LOST, EXTERNAL and UNFINISHED are told apart |
| 4 | [real_engine.py](../splitrestore/real_engine.py) | 20 min | How the same thing is done with real stores |
| 5 | [space.py](../splitrestore/search/space.py), [methods.py](../splitrestore/search/methods.py), [schedule.py](../splitrestore/schedule.py) | 30 min | How the worst and the safer plan are found |

## 1. The app: `medroute/handlers.py`

There are four jobs. Each one is a Python **generator**: it stops at every `yield`, which stands after each write.

| Function | Writes, in this order |
|---|---|
| `upload_prescription` | file |
| `checkout` | payment (external), order, box, queue message |
| `sensor_reading` | reading, and a queue message if it is too hot |
| `process_order` | charge (external), invoice, order completed |
| `handle_overheat` | alert, box marked unsafe |

**Why generators?** The simulator lets virtual time pass at each `yield`, so other customers' writes fall in between. Lambda and the worker containers call `run`, which goes through without
stopping. One copy of the code therefore serves the simulator, both engines and both deployments.

**The most important lines** are at the start of `process_order`. The worker skips an order that is completed and reuses an existing invoice. Without the option `idempotency` it does not ask the payment company. If a
restore made the app forget a charge, it charges again.

**The options.** `with_job` writes a note into the outbox in the same transaction as the data. `job_done` removes it. `relay` runs when the app starts and queues every open note again.

## 2. The restore without databases: `splitrestore/fast_engine.py`

`FastEngine.evaluate` is the heart of the project. It has five steps:

1. `plan.cuts(log)` turns each backup time into a position in the event log.
2. `restored` gives every store its content at its own position. The queue is empty if it has no backup. The payment ledger is complete, because it was never wiped.
3. `repair` runs if the plan contains it. The outbox is sent again if the app has one.
4. `settle` lets the app finish all waiting messages with the real handlers.
5. `assess` checks the rules.

**Why step 4 comes before step 5:** an order that is still being processed is not damage.

`no_disaster` runs the same check on the final state without a wipe. It must find nothing.

## 3. What counts as damage: `splitrestore/damage.py`

`Truth` remembers the state just before the disaster, and for every fact the write that first made it true.

`assess` does two things:

- It takes every broken rule and asks: when did the missing write happen? If it happened **after both backups**, no gap is to blame, and the queue message was lost: UNFINISHED. Otherwise the gap is to blame: TORN. Rules about the payment company are
  EXTERNAL.
- It compares the facts before and after. What is gone, and not already named by a broken rule, is LOST.

**Example.** The alert is written at 10:42 and the unsafe mark at 10:43. Orders are backed up at 10:41 and sensors at 10:44. The mark (10:43) came before the sensor backup (10:44), so an orders backup at that time would have contained it. The gap is to blame: TORN. If both
backups are taken at 10:42, the mark came after both. Its message was lost: UNFINISHED.

## 4. The same with real stores: `splitrestore/real_engine.py`

`RealEngine.evaluate` loads each store to its backup position, takes a real backup, writes the rest, wipes everything and calls `recover`. `compare` runs both engines and lists every record that differs.

`guard` in [private.py](../splitrestore/deployments/private.py) and [public.py](../splitrestore/deployments/public.py) runs before every wipe. It checks that the target is on this computer and that it really is this project's server.

## 5. Search and schedule

- `Space` lists only times at which something is written, because nothing changes in between.
- `guided` starts from good random plans and climbs: it moves one backup at a time while the damage grows, then starts again somewhere else.
- `ai_guided` does the same, but a model ranks the plans first. `features` in [model.py](../splitrestore/model.py) computes the model's input without a restore.
- `recommend` compares schedules on tuning runs. The report then tests the winner on other runs.

## Questions to test yourself

1. What happens if the backup falls between "order created" and "message queued"? *(The order waits for ever. An outbox prevents it, because the note is saved together with the order.)*
2. Why does an outbox alone cause double charges? *(It sends the job again, and the worker cannot see that the money was already taken.)*
3. Why is TORN zero when all backups are taken at the same instant? *(Every missing write then comes after both backups.)*
4. Why can the damage be greater with a write pause? *(If it ends before the last backup starts, the waiting writes land before that backup, and the gap grows.)*
5. Why must training and test runs have different seeds? *(Otherwise the model is tested on runs that it already knows.)*
6. Why do you compare whole states and not only the scores? *(Two different states can have the same score.)*
7. What would you have to write for another app? *(Its handlers, its key names, its rules in YAML and its repair step. The event log, the search and the schedule stay the same.)*
8. Where could your results be wrong? *(One app, invented traffic, small stores, an emulator, and rules that only find what they describe.)*
