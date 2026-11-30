---
name: context
description: Gather the context for work in a ticket workspace, at the low, medium or high level the operator names. Use on the first prompt describing what to build or change, or when the user mentions the ticket or Linear.
---

The Linear issue key is the name of the ticket root. In a subplan directory the research files are still the ticket root's, `../research.md` and the dated files beside it, a `code <repo>` question is answered from the subplan's own worktree, and the fetch covers the subplan's worktrees. You read the issue, its comments and the prompt. Never read code or query a system yourself, agents answer everything else, except where the level below says otherwise.

## Level

The operator sets the level, `low`, `medium` or `high`, in the prompt. A prompt that names none stops for one AskUserQuestion before anything else runs. Never infer it from the issue. A rerun asks again unless its prompt names one.

| | low | medium | high |
| --- | --- | --- | --- |
| Prior work | Skipped | Run | Run |
| `code <repo>` | You read the worktree yourself, no agent | One Explore, medium, per worktree, never split | One Explore, very thorough, per worktree, split by topic over about five questions |
| `code all` | You run the `git grep` yourself | One Explore | One Explore |
| `live` | One investigator for every system | One investigator per system | One investigator per system |
| `upstream` | Goes under Open | One Explore per upstream | One Explore per upstream |
| Wave 2 | Skipped | Skipped | Run |

The sections below describe `high`. The table overrides them at the other levels.

## Refresh, at the start

Before reading the issue, start one background Bash command running `git -C <worktree> fetch origin` for every git worktree in the ticket directory. A checkout outside the ticket that an answer depends on fetches only its target, `git -C <checkout> fetch origin <target branch>`. Never pull or merge, agents read the origin refs. Never discard stderr.

A checkout's target is the output of `git symbolic-ref refs/remotes/origin/HEAD` in it, never an assumed `main`.

## Questions

Write neutral questions to `research-<date>.md`. A question names what to find, never the intent or the ticket. Tag each one:

- `code <repo>`: answered from that worktree.
- `code all`: identifiers the ticket depends on, searched across every checkout under the work root, including repos outside the ticket.
- `live <system>`: a GCP project, cluster or other running system. Identifiers the work depends on, such as project ids, groups, VPCs, namespaces, hostnames and ports, are always live questions.
- `upstream <chart or module>@<version>`: behaviour of a third party chart or module at the version the repos pin.

## Prior work

Before wave 1, invoke `ticket:recall` with the repos in the ticket and the nouns of the issue. Its hits go under `### Prior work` in `research-<date>.md`, one line per item that applies, prefixed with the ticket key and its closed date. A gotcha that bears on a question sharpens that question's brief.

## Wave 1

One message launches every agent. A brief holds the questions, the path or system to answer them from, and the demand for file:line references or command output. Never the ticket, the issue text or the intent.

- One Explore, very thorough, per worktree with `code` questions. Over about five questions, split them by topic across several agents.
- One Explore for `code all`, running `git grep` at each checkout's origin/HEAD target as last fetched, never fetching.
- One investigator per live system, all of that system's questions in one brief.
- One Explore per upstream, reading the source at the pinned version from a temporary directory outside the ticket.

## Wave 2

Questions that wave 1 answers raise go out in one more message, once. A question still unanswered after it goes under Open, never a guess or a placeholder.

## research-<date>.md

```markdown
# <KEY> research

## <date>

| Repo | HEAD | Target | Target commit |
| --- | --- | --- | --- |

### <question> `<tag>`

<The agent's answer verbatim, with its references.>

### Open

- <Question no answer resolved.>
```

A rerun writes a new file. A rerun on the same day names it `research-<date>-<n>.md`, n counting from 2. Earlier files stay.

## research.md

An index, one line per question, `- <question> <tag>: research-<date>.md`, naming the dated file that answers it. An open question is indexed as `- <question> <tag>: open, research-<date>.md`. A rerun adds its questions and repoints a question it answers again, with Edit, never a shell append.

## Reply

From `research-<date>.md`, in this order: what the issue asks, what the user's prompt adds or changes, the current state per repo, constraints found, and the open questions. Facts only, no proposals, no next steps.
