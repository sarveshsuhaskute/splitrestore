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

## Second round: stronger protections

- [x] Idempotency key and transactional outbox, encrypted backups, TLS for the private stores
- [x] E7 (fixes compared), E8 (snapshot against naive export), E9 (Kubernetes), 20 live runs, E4 and E5 again
- [x] Dashboard switches and the page "Fixes and scaling", all documents, guide through the code
- [x] From a clean start: `make clean`, `make setup`, `make test`
- [ ] Rebuild the images with the last fix (start-up of the private API), then `make test` once more
- [ ] `make experiments` in one go. Its first half ran and gave the same numbers. It was stopped during the live part, because another
      program used all memory. The saved results are the valid ones from the separate runs

Not done on purpose: OpenStack was not installed, and nothing was deployed to real AWS.
