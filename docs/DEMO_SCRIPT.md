# Demo script (5 minutes)

## Before the audience arrives

1. Close programs that use a lot of memory. `memory_pressure | tail -1` should show at least 20 percent free.
2. `make demo` and wait for "Dashboard: http://localhost:8090". Do this at least 15 minutes early.
3. Run the demo once on the private deployment, then press **Start over**.
4. Open a second tab on **Timeline**. Set the projector to 1280 pixels or wider.

## The demo

| Time | Page | Do | Say |
|---|---|---|---|
| 0:00 | Overview | Point at the four stores and the payment company | "One app, four stores, four backup times. The payment company is outside. It survives the disaster and remembers everything." |
| 0:40 | Disaster demo | Press **Start traffic** | "These are real requests to real databases. Customers upload prescriptions and pay. Boxes send temperatures." |
| 1:20 | | At about 200 requests press **Back up** | "Each store is backed up one virtual minute after the other, while people keep ordering. All backup jobs succeed." |
| 1:50 | | Wait 5 seconds, press **Wipe** | "The disaster. Look at the status: the stores are gone. This is a real deletion." |
| 2:15 | | Press **Restore** | "Every store comes back. Everything is green. Most teams stop here and go home." |
| 2:40 | | Press **Reveal damage**. Open the first problem | "This customer paid, but the order does not exist. Here is the exact chain of events and which backup missed it." |
| 3:20 | Timeline | Drag **Orders** slowly to the right, then press **Align all backups** | "Torn damage grows with the gap. If I align the backups it becomes zero, but the payment problems stay." |
| 4:00 | Safer plan | Point at the blue bar | "Our plan was tested on 30 runs it had never seen. It halves the damage from broken rules. It is safer, not safe." |
| 4:40 | Incident report | Press **Save as Markdown** | "This is what the manager gets: timeline, impact, cause, pass or fail, and what to do." |

## Two extras, if you have time

- **Timeline** (traffic normal, seed 7): drag **Orders** to about 10:23:00 and press **Align all backups**. One order is stuck: Unfinished shows 1. Tick **Outbox**: Unfinished becomes 0, but External rises by one, because this customer is now
  charged twice. Tick **Idempotency key** as well, and the double charge is gone. This works for any aligned time from 10:22:30 to 10:23:51.
- **Fixes and scaling:** show the table with 14 and 0 double charges after killed workers.

## If something fails

| Problem | Do this |
|---|---|
| A step shows a red error | Press **Start over**. The demo empties the stores and begins again |
| The private deployment does not answer | Switch to **public** in the menu at the top of the demo page, or the other way round |
| Both deployments are down | Use **Timeline**, **Worst case** and **Safer plan**. They use the fast engine and need no store |
| The browser or the control service is down | `make demo-cli DEP=private` runs the whole disaster in the terminal |
| Docker does not start | Show the charts in `results/charts` and an old report in `docs/examples` |
