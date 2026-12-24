# Incident report: Restore test: private deployment

**Result: FAIL**

226 problems with a total damage score of 383. 20 customers' orders are contradictory, wrongly charged, stuck or incomplete. 226 records written after the backups are missing.

## Targets

| Target | Limit | Measured | Result |
|---|---|---|---|
| RPO (data loss) | 10 min | 11.9 min (files) | FAIL |
| RTO (recovery time) | 60 s | 2.3 s | PASS |

## Timeline

- 10:00:00 Traffic starts
- 10:17:55 Backup of files taken
- 10:18:55 Backup of sensors taken
- 10:19:55 Backup of orders taken
- 10:19:55 The queue is not backed up
- 10:29:52 Disaster: orders, files, sensors and queue are destroyed
- 10:29:52 All stores restored and app idle again after 2.3 real seconds

## Impact

| Category | Problems | Score |
|---|---|---|
| TORN: restored stores contradict each other | 4 | 14 |
| EXTERNAL: the app disagrees with the payment company | 18 | 90 |
| UNFINISHED: work lost with its queue message | 0 | 0 |
| LOST: written after the backup | 204 | 279 |

### Affected customers

- **Neel Shah** (order O-034)
  - [TORN, severity 4] Order O-034 exists, but its prescription file is missing. The customer uploaded it at 10:18:39. The orders backup was taken at 10:19:55 and the files backup was taken at 10:17:55.
  - [TORN, severity 3] Order O-034 is completed, but its invoice is missing. The orders backup was taken at 10:19:55 and the files backup was taken at 10:17:55.
- **Priya Joshi** (order O-035)
  - [TORN, severity 4] Order O-035 exists, but its prescription file is missing. The customer uploaded it at 10:19:04. The orders backup was taken at 10:19:55 and the files backup was taken at 10:17:55.
  - [TORN, severity 3] Order O-035 is completed, but its invoice is missing. The orders backup was taken at 10:19:55 and the files backup was taken at 10:17:55.
- **Sara Patel** (order O-036)
  - [EXTERNAL, severity 5] The customer paid Rs 1,176.00 for order O-036, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Dev Gupta** (order O-037)
  - [EXTERNAL, severity 5] The customer paid Rs 426.50 for order O-037, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Leela Rao** (order O-038)
  - [EXTERNAL, severity 5] The customer paid Rs 988.00 for order O-038, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Sara Menon** (order O-039)
  - [EXTERNAL, severity 5] The customer paid Rs 2,033.50 for order O-039, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Vikram Shah** (order O-040)
  - [EXTERNAL, severity 5] The customer paid Rs 2,013.00 for order O-040, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Zoya Iyer** (order O-041)
  - [EXTERNAL, severity 5] The customer paid Rs 1,033.00 for order O-041, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Nisha Menon** (order O-042)
  - [EXTERNAL, severity 5] The customer paid Rs 1,851.50 for order O-042, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Aarav Khan** (order O-043)
  - [EXTERNAL, severity 5] The customer paid Rs 2,006.50 for order O-043, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Sara Nair** (order O-044)
  - [EXTERNAL, severity 5] The customer paid Rs 2,239.50 for order O-044, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Arjun Das** (order O-045)
  - [EXTERNAL, severity 5] The customer paid Rs 1,674.50 for order O-045, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Ishaan Khan** (order O-046)
  - [EXTERNAL, severity 5] The customer paid Rs 932.50 for order O-046, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Aarav Das** (order O-047)
  - [EXTERNAL, severity 5] The customer paid Rs 983.00 for order O-047, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Dev Iyer** (order O-048)
  - [EXTERNAL, severity 5] The customer paid Rs 1,742.50 for order O-048, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Kavya Nair** (order O-049)
  - [EXTERNAL, severity 5] The customer paid Rs 987.50 for order O-049, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Priya Nair** (order O-050)
  - [EXTERNAL, severity 5] The customer paid Rs 1,438.50 for order O-050, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Ananya Khan** (order O-051)
  - [EXTERNAL, severity 5] The customer paid Rs 1,158.00 for order O-051, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Tara Das** (order O-052)
  - [EXTERNAL, severity 5] The customer paid Rs 636.50 for order O-052, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.
- **Ishaan Patel** (order O-053)
  - [EXTERNAL, severity 5] The customer paid Rs 278.50 for order O-053, but the restored app has no such order. The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55.

## Cause

- The payment company was not affected by the disaster and still has its records. The orders backup was taken at 10:19:55. (18 problems)
- The orders backup was taken at 10:19:55 and the files backup was taken at 10:17:55. (4 problems)

## Recommended action

1. Compare the orders with the payment company's records, rebuild missing orders and refund double charges.
2. Stop delivery of every box listed below until its temperature history has been checked.
3. Take the backups closer together, or hold writes until the last backup has started. A pause that ends earlier can make the damage worse.
4. Ask the affected customers to upload their prescription again. No repair can recreate this file.
5. Run the repair step after the restore and before the app restarts.
6. Back up more often: the oldest backup (files) was 11.9 minutes old.

## Recovery steps (real seconds)

| Step | Seconds |
|---|---|
| wipe | 0.26 |
| restore files | 0.10 |
| restore orders | 0.13 |
| restore sensors | 0.13 |
| restore | 0.16 |
| repair | 0.00 |
| restart | 1.68 |
| finish work | 0.44 |
| recovery | 2.28 |

_Virtual times come from the simulated clock. Real seconds were measured on a laptop and do not represent the performance of a real cloud._
