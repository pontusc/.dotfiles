---
name: plan
description: Plan the work in spec.md as plan.md plus one phase-N.md per detailed phase, detailing only the next phase to work on, or split it into subplans that run in parallel sessions. The operator starts the plan with /ticket:plan once the spec is reviewed, work invokes it for every later phase.
---

Without `plan.md`, run only when the user typed `/ticket:plan`, that is the sign the spec is reviewed. Invoked any other way, stop and say so.

Read `spec.md`, `spec-context.md`, `research.md` and the dated research files it points to. Write `plan.md` beside `spec.md`, and `phase-N.md` for the phase being detailed. In a subplan directory `spec.md` is the subplan's own, and `spec-context.md` and the research files are the ticket root's, one level up.

`plan.md` is the index and stays short. Every phase has a goal, what it should accomplish on its own, stated in a few lines, and a few notes about what happens there, based on the phases before it. A finished phase also carries its outcome in one line. The full detail of a phase, its tasks, test, exit criteria and full outcome, lives in `phase-N.md` and is written only for the next phase to work on.

A phase is detailed only after the previous one is done and its outcome is recorded in its phase file and `plan.md`. When `plan.md` exists, read it and the newest `phase-N.md`. Record the outcome of the finished phase if it is missing, then write the next phase file, revising the later goals when the outcome changed them. The newest phase file's outcome must carry everything the next phase needs, so an earlier phase file is read only when that outcome points at it. Ask before rewriting a phase file that already exists.

Both files are written once and then changed line by line with Edit, never a heredoc, a shell append or a script. Every placeholder line stays in place so a change is an edit of that line. A revised goal or note is an edit of its own lines, never a rewrite of the file.

Before the first phase file of a design that spans several files, workflows or modules, list the structure choices it makes, such as file split, workflow count and triggers, job and module boundaries, naming, each with a stated default, in one AskUserQuestion, and ask which the operator decides. The answers and the remaining defaults go under Shape in the phase file. A later phase reuses them and asks again only for a choice that is new.

Use exactly this structure. Text in angle brackets describes what goes there.

`plan.md`:

```markdown
# <KEY> plan

## Phase 1: <the end state of this phase in a few words>

### Goal

<What this phase accomplishes on its own, a few lines. Why it comes first when that is not obvious.>

### Notes

- <A few points on what happens here, based on the phases before.>

### Repos

- <A repo the phase changes.>

### Outcome

None yet.
```

The Outcome stays `None yet.` until the phase verdict is VERIFIED. Then it holds one line pointing at the phase file. The phase file's Outcome holds what was done, what differed from the plan and why, and what the next phase must know.

`phase-1.md`:

```markdown
# <KEY> phase 1: <the same heading as in plan.md>

### Shape

- Budget: <the platform form in a few lines of yq, jq or gh, the expected file and line count, and the reason if it must be larger.>
- <One structure choice per line, the option taken, and operator or default.>

### Tasks

- [ ] T1 <Title>: <One unit of work per box. The code, config or command shape it needs sits inline under the box, trimmed to what the implementer would otherwise guess.> Repo: <repo>.
  - [ ] <A nested box is a sub-step of the box above it.>
- [ ] T2 Operator: <Title>: <a task the operator must run themselves, and why.>
- [ ] T3 <Title>: <A task that must wait for another because both touch the same state, root module or lockfile.> Repo: <repo>. Waits for: T1, T2.

### Test

<Where this phase gets exercised: the environment, PR or deployment used to try it, and how it is exercised there.>

### Exit criteria

#### Automated

- [ ] <A command an agent runs, with the expected result.>

#### Manual

- [ ] <A check only the operator can make, and how.>

### Review gate

<What the operator reviews before the next phase starts. Or None, and why no operator review is needed.>

### Verdict

None yet.

### Outcome

None yet.

### Rulings
```

`plan.md` and the phase files are parsed to draw the plan in the review pane, `alt+i` then `2`, where the operator reads it. The operator never reads the files, so the structure above is exact:

- A top level task box starts with its id, `T1` counting up through the phase, then a title of at most six words, then a colon. An Operator task puts `Operator:` between its id and its title. An id is never reused or renumbered, a task added later takes the next free one.
- `Repo: <repo>.` names the one worktree the task changes. An Operator task or a task that changes no worktree has none.
- `Waits for: T1, T2.` lists ids of the same phase and nothing else.
- A nested box has no id.
- The headings and the `None yet.` of an Outcome are kept letter for letter.

A box is checked only with its evidence on the same line, appended after the text as ` Evidence: <file path, commit SHA, or command and its result>.` A box without evidence stays unchecked. A box checked for the operator's word cites it, ` Evidence: operator confirmed.`

Tasks never commit or push. A phase leaves its changes uncommitted for the operator to review, and a commit comes only from the operator or from their explicit approval.

A phase ships from the ticket branch, the output of `git -C <worktree> branch --show-current`. Shape and Tasks never name or create a branch for the phase, and branch naming is not a structure choice.

The phase being worked on has Goal, Notes, Repos and Outcome in `plan.md` and its own phase file. Every later phase has Goal, Notes, Repos and an Outcome of `None yet.`, and gains its phase file when its turn comes.

Before presenting a phase file, a reviewer checks it against `spec.md`, `spec-context.md` and its own Shape. A task list several times the budget, a task that settles a structure choice Shape does not name, a task or Shape line that creates a branch for the phase, a Shape or task line that contradicts `spec.md` or adds behaviour it does not imply, a top level task box without an id and title, a `Repo:` or `Waits for:` that departs from the structure, or a phase file over 400 lines, is a finding. Fix its findings first.

When the operator invoked it, the reply ends with this line: Next step: the operator reads the plan in the review pane, `alt+i` then `2`, and runs `/ticket:work`. Nothing runs until then. With subplans the line under Subplans replaces it.

## Subplans

The first plan of a ticket asks one AskUserQuestion before anything is written: a single plan, or the split you propose, naming each subplan, its end state and its repos. Propose a split only when every subplan reaches an end state of its own, the subplans can merge in any order, and no two share a state, root module or lockfile. Work that must land in order is phases of one plan, never subplans. A single plan follows the rest of this skill unchanged.

With subplans:

- A subplan name is lowercase letters, digits and hyphens, never a repo name, the part after `<KEY>/` of the branch the ticket root's worktrees are on, or the name of a subplan this ticket already closed. It names the subplan's directory in the ticket root, its branch `<KEY>/<name>` and its claude session `<KEY>-<name>`.
- `plan.md` in the ticket root is the index below. It has no phases and no phase files.
- `<name>/spec.md` holds that subplan's share of `spec.md`, in the same sections. `spec-context.md` stays whole in the ticket root.
- `<name>/plan.md` and `<name>/phase-1.md` follow the structure above, their headings carrying `<KEY> <name>` for `<KEY>`. Every subplan has its first phase detailed now, so its session only has to start work. The structure choices of all subplans go in one AskUserQuestion, and the reviewer checks every subplan.
- Then each subplan is opened from the ticket root, one subplan per Bash call: `~/.config/tmux/workspace/main.py subplan <name> --repo <repo>`, `--repo` repeated for each repo the subplan changes. It cuts the worktrees at `<name>/<repo>` and opens the subplan's own tmux session, and prints that session's name. Never create a worktree or a branch any other way. A failure is reported, never worked around.
- The reply ends with this line: Next step: the operator reads the plan in the review pane, `alt+i` then `2`, and runs `/ticket:work` in each subplan session, naming the sessions. Nothing runs until then.

```markdown
# <KEY> plan

## Subplan <name>: <the end state of this subplan in a few words>

### Goal

<What this subplan accomplishes on its own, a few lines.>

### Repos

- <A repo the subplan changes.>

### Outcome

None yet.
```

Run again in a ticket root whose `plan.md` is the index, this skill adds or revises a subplan only when the operator asks for it, and never writes a phase there.

The Outcome stays `None yet.` until the subplan's last phase is VERIFIED. A subplan session that learns a fact the research lacks writes it to the ticket root's research files.
