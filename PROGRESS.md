# Progress

Resume by reading this file, then DECISIONS.md. Work continues at the first unchecked step.

- [x] 1. Machine check, emulator smoke test (`scripts/smoke_emulator.py`)
- [x] 2. Event log, fast engine, rules and tests
- [x] 3. Public deployment and real engine
- [x] 4. Search methods and safer schedule
- [x] 5. Private deployment
- [x] 6. Dashboard
- [x] 7. AI model and experiments
- [x] 8. Documents
- [x] 9. Extras: CloudSim Plus and VM snapshot were run. OpenStack and AWS are documents only
- [x] 10. Definition of done: clean, setup, test, demo and experiments were run from a clean start on 24 December 2026.
  The full disaster was completed on both deployments, in the browser and in the terminal

## Second round: stronger protections (in progress)

- [x] Idempotency key and transactional outbox as app options, in the fast engine and both real deployments
- [x] Backups encrypted (AES-256-GCM, tamper-evident), private stores accept only TLS (`make setup` adds BACKUP_KEY to `.env`)
- [x] Slow backups and naive page-by-page exports in live mode (`run_live(..., slow=(seconds, method))`), profile `busy`
- [ ] E7: compare the fixes on 30 unseen seeds, also with a ledger that stores less (`FastEngine(ledger_detail="minimal")`).
      Count rebuilt orders without customer or box as well: no rule sees them, so "minimal" looks as good as "full" today
- [ ] E8: snapshot against naive export at equal duration. The first trial is not valid: a pacing bug, now fixed, let the export run longer
- [ ] E4, E5 and live mode again: TLS and encryption changed the timings. Use 20 live runs per deployment
- [ ] Kubernetes (image rancher/k3s:v1.35.12-k3s1): scaling of workers, failover, autoscaling
- [ ] Dashboard: switches for the protections and a page for E7 to E9
- [ ] Documents: REPORT, VIVA, SLIDES, README, DECISIONS, and a guide through the code for the viva
- [ ] Clean start again: clean, setup, test, demo, experiments

The report still describes the first round. Its E5 and live timings were measured before TLS and encryption.
Not done on purpose: OpenStack was not installed, and nothing was deployed to real AWS.
