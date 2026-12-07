# DEMO-1 workers phase 2: workers scheduled onto the pool in staging

### Shape

- Budget: two values files.

### Tasks

- [x] T1 Toleration and node selector: the worker Deployment tolerates the taint. Repo: api. Evidence: `git diff`, Waits for: T9. Repo: wrong.
  - [x] Add the toleration.
  - [ ] Add the selector.

  ```yaml
  - [ ] not a task
  ```

- [x] T2 Pool name as chart value: `workerPool` in values. Repo: api. Evidence: values.yaml.
- [ ] T3 Pool value for staging: set `workerPool: workers`. Repo: api. Waits for: T2.
- [ ] T4 Operator: Sync staging: the sync is a remote write. Waits for: T3.
- [ ] T5 Staging pool minimum 2: one variable. Repo: infra.
- [ ] T6 Load test: 500 jobs. Repo: api. Waits for: T4, T5.

### Test

Staging.

### Outcome

None yet.
