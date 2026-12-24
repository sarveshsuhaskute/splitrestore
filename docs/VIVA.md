# Viva: 30 likely questions

Numbers come from `results/tables`. Look there if you want more detail.

## The idea

**1. What does your project do in one sentence?**
It destroys and restores a demo cloud app, then checks whether the restored data is still correct, not just whether the services run.

**2. Why is "all services are up" not enough?**
Each store is backed up at a different time. After a restore, the orders may be from 10:41 and the sensor data from 10:44. Both databases work, but together they tell a false story.

**3. Give a concrete example.**
A box overheats at 10:42. The alert is in the sensor backup of 10:44. The orders backup of 10:41 still says the box is safe. A customer could receive spoiled medicine.

**4. What are TORN, LOST and EXTERNAL?**
TORN: two restored stores contradict each other. LOST: data written after the backup is gone. EXTERNAL: our app disagrees with the payment company, which was not affected by the disaster.

**5. Why did you add UNFINISHED?**
The queue is normally not backed up. A paid order whose message is lost waits for ever. No timing gap causes this, so calling it TORN would be wrong.

**6. How do you decide between TORN and UNFINISHED?**
I look at when the missing write happened. If it happened before one of the two backups, the gap is the cause: TORN. If it happened after both, the message that would have done the work was lost: UNFINISHED.

**7. Why do you let the app finish its work before checking?**
An order that is still being processed is not damage. I check only when no message is left.

**8. How do you know the checker itself is right?**
Three ways: hand-made examples with known damage for every rule, clean examples that must give zero, and a control run without a disaster. The control run gave zero problems in every test.

## The engines

**9. What is the event log?**
A numbered list of every committed write: time, store, key, value and which earlier write caused it. The same seed always gives the same log.

**10. How does the fast engine work?**
It replays the log up to each store's backup time, in memory. Then it runs the real app code on the remaining messages and checks the rules. One plan takes about one millisecond.

**11. What does the real engine do?**
It loads the real stores, takes real backups, deletes everything, restores, restarts the app and checks. It confirms what the fast engine says.

**12. What if they disagree?**
Then one of them has a bug. The experiment lists every disagreement with the exact records. The comparison covers every record in every store, not only the score.

**13. Is the fast engine perfect?**
No. It assumes a backup is an instant copy. In live mode a backup takes time and customers keep writing. Live results can therefore differ from the prediction, and the report shows by how much.

**14. Why is the payment ledger never wiped?**
It belongs to another company. A real disaster in our cloud does not delete their records. That makes it an independent witness.

**15. How can a customer be charged twice after a restore?**
The money was taken, but the restored app forgot it. If the queue message is also restored, the worker processes the order again and charges again. An idempotency key at the payment company would prevent it.

## Search and AI

**16. Why do you test only event boundaries?**
Between two writes nothing changes, so all backup times in between give the same result. This turns endless possible times into a finite list.

**17. Did that idea have a trap?**
Yes. A test with a hand-computed answer showed that one more moment matters for the sensor store: when the box is marked unsafe. The content does not change there, but the cause of the problem does. I added these moments.

**18. Which search method is best?**
On small runs, AI-guided search needed 22 tests (median) to reach 95 percent of the true worst score. Guided search needed 48. Random search did not get there in most runs.

**19. So did AI help?**
Yes for finding a good result with few tests. With many tests, plain guided search is equally good: on normal runs it ended at 99.4 percent and AI-guided at 98.9 percent. The AI ranking without local search got stuck near 80 percent.

**20. What does the model learn from?**
From simulated runs of this project. Inputs are gaps between backups and counts of writes in those gaps. Training uses 60 runs and testing uses 20 other runs, split by seed.

**21. An R² of 0.999 looks too good. Why?**
Most of the total score is lost data, which grows directly with the age of the backup, so it is easy to predict. The harder part, torn damage, has an R² of 0.965, and the ranking inside one run is weaker (0.91).

**22. Why not search for the highest total damage?**
The answer is trivial: back up as early as possible. An old backup always loses more. Torn damage shows the effect of the timing gap.

## The safer plan

**23. What do you recommend?**
Back up orders first, then sensors, then files, and run a repair step after the restore. The repair uses the payment ledger to rebuild orders and checks all readings again.

**24. How much better is it?**
On 30 unseen runs the mean damage from broken rules fell from 92.6 for the best simple baseline to 46.7, about half.

**25. Is it safe then?**
No. About 11 orders per run (median) still had no prescription file. No repair can recreate a file that is in no backup. These customers must upload it again.

**26. Does it help to back up everything at the same instant?**
It removes TORN damage completely. But the broken-rule score hardly changes (90.5 against 91.2), because more payments then have no order. That surprised me, and it shows that alignment alone is not the answer. The BAC paper mentions the same price in words: going back to the oldest backup is consistent but loses more data.

**27. Does a short write pause help?**
Only if it lasts until the last backup has started. It then removes TORN damage. It also delays customers' writes, and it does not help against EXTERNAL damage.

## Cloud and limits

**28. What are RPO and RTO?**
RPO is how much recent data we may lose, measured in time. RTO is how fast we must be back. Both limits are in `config/settings.yaml`, and every incident report shows pass or fail.

**29. Did you use real AWS?**
No. The public version runs on Floci, a free local emulator, with real Lambda containers. The seconds I measured say nothing about real AWS.

**30. Is this new? What did others do?**
The problem is known. The BAC theorem says that a backup of a whole microservice app cannot keep both full availability and consistency. It is an informal proof without measurements. It names the damage broken links, orphan state and missing state, which are mostly my TORN problems. A 2020 paper repairs broken links with cached copies. An SAP patent checks and repairs records after a restore. AWS Backup tests whether a restore works and how long it takes. My project adds a tool that measures the damage of a chosen timing, searches for the worst timing, and tests a schedule on unseen runs. I do not claim to be the first.
