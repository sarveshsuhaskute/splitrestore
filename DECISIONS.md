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
