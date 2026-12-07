import { expect, test } from 'claude-code/testing'

import { assemblePlan, subplanNames } from './plan'

const INDEX = `# DEMO-1 plan

## Subplan workers: workers on their own pool

### Goal

Workers run on a dedicated pool.

### Repos

- api
- infra

### Outcome

None yet.

## Subplan alerts: queue depth alert

### Repos

- monitoring

### Outcome

Done, see alerts/plan.md.
`

const WORKERS = `# DEMO-1 workers plan

## Phase 1: pool exists

### Repos

- infra

### Outcome

Done, see phase-1.md.

## Phase 2: workers scheduled

### Outcome

None yet.

## Phase 3: production

### Outcome

None yet.
`

const PHASE_2 = `# DEMO-1 workers phase 2: workers scheduled

### Tasks

- [x] T1 Toleration: the Deployment tolerates the taint. Repo: api. Evidence: diff, Waits for: T9. Repo: wrong.
  - [x] Add the toleration.
  - [ ] Add the selector.

  \`\`\`yaml
  - [ ] not a task
  \`\`\`

- [x] T2 Pool name as chart value: \`workerPool\` in values. Repo: api. Evidence: values.yaml.
- [ ] T3 Pool value for staging: set it. Repo: api. Waits for: T2.
- [ ] T4 Operator: Sync staging: a remote write. Waits for: T3.
- [ ] T5 Load test: 500 jobs. Repo: api. Waits for: T3, T4.

### Exit criteria

- [ ] not a task either
`

const LEGACY = `# OLD-1 phase 1: old format

### Tasks

- [x] Workflow: \`map-argo-resources\` gains the path check as its last step. Evidence: diff.
- [ ] Operator: open and merge the phase PR from the ticket branch. Waits for: the workflow task.
`

test('an index lists its subplans', () => {
  expect(subplanNames(INDEX)).toEqual(['workers', 'alerts'])
  expect(subplanNames(WORKERS)).toEqual([])
})

test('subplans, phases and tasks are read from the ticket files', () => {
  const plan = assemblePlan({
    'plan.md': INDEX,
    'workers/plan.md': WORKERS,
    'workers/phase-2.md': PHASE_2,
  })
  const [workers, alerts] = plan.subplans

  expect(alerts?.label).toBe('Done. alerts: queue depth alert')
  expect(alerts?.phases).toEqual([])
  expect(workers?.phases.map(phase => phase.status)).toEqual(['done', 'active', 'open'])
  expect(workers?.phases.map(phase => phase.repos)).toEqual([
    ['infra'],
    ['api', 'infra'],
    ['api', 'infra'],
  ])
  expect(workers?.phases[1]?.tasks).toEqual([
    { id: 'T1', label: 'T1 Toleration 1/2', status: 'done', repo: 'api', waits: [], isOperator: false },
    { id: 'T2', label: 'T2 Pool name as chart value', status: 'done', repo: 'api', waits: [], isOperator: false },
    { id: 'T3', label: 'T3 Pool value for staging', status: 'active', repo: 'api', waits: ['T2'], isOperator: false },
    { id: 'T4', label: 'T4 Sync staging', status: 'open', repo: '', waits: ['T3'], isOperator: true },
    { id: 'T5', label: 'T5 Load test', status: 'open', repo: 'api', waits: ['T3', 'T4'], isOperator: false },
  ])
})

test('a plan without subplans is one group under its own title', () => {
  const plan = assemblePlan({ 'plan.md': WORKERS, 'phase-2.md': PHASE_2 })

  expect(plan.subplans.map(subplan => subplan.label)).toEqual(['DEMO-1 workers plan'])
  expect(plan.subplans[0]?.phases[1]?.tasks.length).toBe(5)
})

test('a task without an id gets its position and its first words', () => {
  const plan = assemblePlan({
    'plan.md': '# OLD-1 plan\n\n## Phase 1: old format\n\n### Outcome\n\nNone yet.\n',
    'phase-1.md': LEGACY,
  })

  expect(plan.subplans[0]?.phases[0]?.tasks).toEqual([
    { id: 'T1', label: 'T1 Workflow: map-argo-resources gains the path check', status: 'done', repo: '', waits: [], isOperator: false },
    { id: 'T2', label: 'T2 open and merge the phase PR', status: 'active', repo: '', waits: [], isOperator: true },
  ])
})

test('a ticket without plan.md has no plan', () => {
  expect(assemblePlan({})).toEqual({ subplans: [] })
})
