---
name: close-out
description: >-
  Finish and close a work session at a clean, verified stopping point, with
  nothing lost and nothing stale left behind. Use when the user says "close
  this out", "finish the session", "wrap this up", or when the agreed task is
  complete. Decides which unsaved or uncommitted work is worth keeping and
  saves or commits only that, offers to push it,
  cleans up merged branches, searches the knowledge docs for stale,
  contradictory, or overstated information and corrects it, runs final checks, and gives an honest summary. Follow the
  project's own instructions and approval rules.
---

# Session Closeout

Closeout turns a session's work into a trustworthy stopping point. Its goals:

1. **Nothing worth keeping is lost.** Reason over what the session produced
   that is not yet saved or committed, and decide what has lasting value: task
   outputs, decisions, findings, and anything the user asked for. Save or commit
   only that, where it belongs. Scratch files, intermediate extracts, caches,
   test runs, screenshots, and duplicate copies of one working item are
   usually not retained, though the user may sometimes want to keep them (a
   test file that becomes part of the suite, a screenshot that documents a
   result). A session that commits everything buries the useful work in noise.

   Ground that judgment in context. Understand the environment you are in (a
   throwaway cloud container, a worktree, the user's own folder, a shared
   repo) and the project's conventions for where things live. Then reason over
   the conversation with the user: what they asked for, what they reacted to,
   what they said to keep or drop, and what the work was for. The chat is the
   best evidence of what is worth keeping.

   Look at the workspace two ways. Structurally: where each file sits, what
   sits beside it, naming patterns, and which folders hold durable work versus
   scratch. Logically: what each file is for, what it depends on or feeds, and
   whether something else already holds the same information. Open and read
   the relevant files rather than judging from names alone.
2. **The knowledge docs are accurate.** Search the project's knowledge docs for
   information that is stale, contradictory, misrepresentative, or overstated,
   for example a side detail of the session recorded as if it were the key
   outcome, and correct it so the written state matches reality.
3. **The closing report is honest.** Verify the agreed scope with checks that
   ran, and report what is actually done, nothing more.

## Guardrails

- Follow local instruction files (CLAUDE.md, AGENTS.md, a repo's own rules)
  and the user's approval requirements. Where they conflict with this skill,
  for example on what to commit, delete, push, or merge, the local
  instructions win. Default to them and note the difference in the summary.
- Finish the agreed scope, but do not add unrelated improvements.
- Do not silently change behavior while "cleaning up."
- Delete what has no lasting value, whoever created it: temporary files,
  scratch work, screenshots, duplicate copies, superseded drafts. Clearing
  clutter is part of the job, so do not hold back out of caution.
- Never delete source material, evidence, archives, finished deliverables, or
  anything the project's instructions protect. List every deletion in the
  summary.
- Do not claim a check passed unless it ran successfully.
- Do not initialize version control.
- In a git repository, commit the session's work as step 6 describes. Pushing,
  releasing, and deploying are up to the user: do them only when the user asks.
  Never include unrelated changes.

## Workflow

### 1. Re-read the Definition of Done

Identify the user's requested outcome and any project-specific completion rules.
Inspect the current workspace rather than relying only on chat history.

Classify remaining items:

- **Required:** needed to satisfy the request.
- **Verification:** checks that prove the result.
- **Optional:** useful ideas outside the agreed scope.

Complete required work when feasible. Record optional ideas without expanding
the task.

Then state the Definition of Done as Gherkin, one `Scenario` per **Required**
item. Optional ideas get no scenario. Do not build a second taxonomy either:
**Verification** items are the `Then` lines of the scenarios they prove.

Print the scenarios in the chat so the user can see them, both here and with
their statuses in step 7. Do not write `.feature` files. Closeout
leaves no per-session artifacts behind (step 5), and the schema exists to make
the final report falsifiable, not to produce another document.

Write every `Then` as an observation someone else could repeat. A `Then` that
cannot be settled by running something, or by reading a named file or state, is
reported as a manual check in step 7 and never as a pass.

#### Schema

A subset of [Gherkin](https://cucumber.io/docs/gherkin/reference):

- `Scenario:` one required outcome, named for the outcome rather than the task.
- `Given` the state before this session's change.
- `When` the action taken, or the check to run.
- `Then` the observable result that proves it.
- `And` / `But` continue the preceding step type.
- `Rule:` optional, groups scenarios that share one project rule.
- A data table (`|`) carries repeated rows of one shape, such as files changed
  or counts reconciled.

Steps read in `Given` / `When` / `Then` order. Use `<angle brackets>` for a
value filled in from the workspace.

```gherkin
Scenario: <outcome the user asked for>
  Given <the state before this session's change>
  When <the action taken, or the check to run>
  Then <the observable result that proves it>
```

### 2. Inspect the Final State

Review the files changed during the task and, when available:

- version-control status and diff;
- generated outputs;
- status, plan, or task files;
- temporary artifacts created during the work;
- relevant links and references.

Work with pre-existing changes. Do not revert or absorb unrelated user work.

### 3. Run Relevant Checks

Run the `When` of each scenario from step 1 and observe whether its `Then`
holds. Use the project's existing validation commands. Choose checks
proportional to the change, such as:

- focused tests;
- lint or formatting checks;
- build or type checks;
- link or schema validation;
- rendered or visual inspection;
- a representative end-to-end workflow.

If no automated checks exist, perform the strongest practical manual check and
say that automated coverage was unavailable. A scenario settled that way is
reported `MANUAL`, never `PASS`.

When a check fails:

1. determine whether the failure was introduced by this task;
2. fix it if it is within the agreed scope and safe to address;
3. rerun the relevant check;
4. otherwise record the failure, mark the scenario it belongs to `FAIL`, and do
   not call the closeout fully successful.

### 4. Reconcile Project State

Update the status surfaces the project keeps (a status or README section, a
work log, a changelog, a task board or issues) so they match the actual
workspace:

- each still-open item and the single next action are stated;
- nothing already proved this session is left listed as open;
- links and file references resolve;
- documented counts and states are current (replaced, not accumulated);
- intentional differences remain documented rather than "corrected".

Logs stay logs: append to them where the project keeps them. Status pages are
snapshots: replace their content rather than piling on dated notes.

#### Search for stale information

Status pages are not the only place that goes out of date. Search the project's
knowledge docs for anything stale, outdated, contradictory, misrepresentative,
or overstated:

- statuses, counts, versions, dates, and "next step" lines in READMEs, indexes,
  plans, specs, and memory pages;
- references to files, branches, PRs, issues, or names that were renamed,
  merged, closed, or deleted this session (`grep` for the old names);
- open issues or to-dos the session completed, and decisions it superseded;
- two docs that now disagree with each other;
- claims that overstate what happened, such as a minor detail of the session
  written up as the key outcome, or "done" where it was only drafted;
- front matter (YAML, TOML, or any other kind) on the files the session
  touched or that describe its work: status, dates such as `updated` or
  `last_reviewed`, version, owner, tags, and related links should match the
  file's current content and state;
- links that no longer resolve.

Correct each finding in place when it is plain fact (a count, a status, a
renamed path). When a fix would change meaning or a decision, list it for the
user instead of rewriting it. Report every finding in the summary, fixed or
not.

Do not create multiple status files that repeat the same information.

### 5. Clear Out Disposable Files

Delete files that have no lasting value, using the same keep-or-disposable
judgment as step 6, grounded in the environment and the conversation (see
goal 1): scratch outputs, temporary extracts, obsolete generated
files, screenshots, test runs, and duplicate copies of one working item. A file
does not need to have been created by this session to be cleared, and being a
user's file does not by itself make it worth keeping.

Always keep:

- source material and evidence;
- archives;
- finished deliverables and the current version of each working item;
- anything protected by project instructions.

When a file's value is genuinely unclear, leave it and name it in the summary
so the user can decide. List every file deleted.

### 6. Git and GitHub

Run this step when the workspace is a git repository. Skip it otherwise, and
do not initialize one.

**Secure the session's work.** A temporary session (a cloud container, a
worktree, a scratch clone) is thrown away when it ends, and anything not
pushed is lost with it.

1. Run `git status` and list every untracked or modified file.
2. Reason over each one, using the environment and the conversation with the
   user (see goal 1), and sort it: **keep** only what has lasting value
   (task output, a decision, a finding, or something the user asked for), or
   **disposable** (scratch, intermediate extracts, caches, build output, test
   runs, screenshots, duplicate copies of one working item; step 5 clears
   these). These are usually disposable, not always: keep a test file that
   belongs in the suite or a screenshot that documents a result. The default
   is disposable: a file earns its
   place in the repo. When a file could go either way, do not commit it; name
   it in the summary so the user can decide.
3. Stage only the keep files, inspect the diff, and commit with a clear
   message. Leave unrelated pre-existing changes untouched.
4. Confirm `git status` is clean apart from files deliberately left out.

**Push, open a PR, and merge only as the user asks.**

Do exactly what the user requested for delivery, and nothing beyond it:

- If the user asked for a push, push. If they asked for a push and a merge, or
  a push, a pull request, and a merge, do all of it, following the project's
  merge rules.
- If the user did not ask, do not push, open a pull request, or merge. Report
  whether the branch has commits GitHub does not have yet, and offer. In a
  temporary session, say plainly that unpushed commits are lost when the
  session ends.

When you push, push the working branch (`git push -u origin <branch>`), never
the default branch unless the project's written workflow says to, and confirm
the remote tip equals the local tip (`git ls-remote`).

**Clean up old branches.** For each branch, local and remote, that this
session or earlier sessions created:

- **Delete** only when its pull request is merged, or its tip is already
  contained in the default branch, and its tip has not moved since the merge.
- **Keep** the default branch, protected branches, anything with an open pull
  request, anything with unmerged commits, and any branch the project marks to
  keep (for example `hold/`).
- List what will be deleted and get the user's go before deleting. Record each
  deleted branch's tip SHA so it can be restored.
- If the host refuses deletion (for example, a cloud session without that
  permission), say so, link each merged PR's Delete branch button, and move on.

Pushes, releases, uploads, and deployments are the user's call.

### 7. The Final Report

This is what closeout delivers. Print it in the chat, in plain markdown, in
this order. Keep the
earlier steps' records as you go (files changed, kept, and deleted; checks run;
stale findings) so the report is assembled from evidence, not memory.

**1. Summary.** What was completed, in a few lines. Then, only where they
apply: what remains unresolved and what blocks it; commit, push, PR, and merge
status; stale-information findings, fixed or listed for the user; files left
for the user to decide; and any place local instructions overrode this skill.

**2. File view.** A tree of the workspace the session worked in, whatever
its shape: a code repository, a document folder, a notes vault, a cloud drive,
or several roots at once (show each root). Show the hierarchy down to the
files that matter, with a pin on each file or folder the
session touched. Collapse untouched branches to one line. Use these pins:

| Pin | Meaning |
|---|---|
| `+` | added |
| `~` | changed |
| `-` | deleted |
| `→` | moved or renamed (show the new path) |
| `?` | left for the user to decide |

```text
<workspace root>/
├── <folder>/
│   ├── <file>                  ~ <what changed>
│   └── <file>                  + <why it was added>
├── <folder>/ …                 (untouched)
└── <folder>/
    ├── <file>                  - <why it was deleted>
    └── <file>                  ? <why it is left for the user>
```

**3. Verification checks.** Every check that ran, of any kind: an automated
test or build, a lint or schema check, a link check, a rendered page or
document inspected, a record read back from a system, or a manual walkthrough.
For each, give what it was, where it ran (the command and directory, or the
file, page, or system inspected), and its result. A check that did not run is listed as not run, with the reason.

| Check | Where it ran | Result |
|---|---|---|
| <command run, or what was inspected> | <directory, file, page, or system> | <observed result> |
| <check> | <where> | not run: <reason> |

**4. Gherkin results.** Every scenario from step 1, printed in full as Gherkin,
with its status: `PASS` when its `Then` was observed, `FAIL` when it was not,
`MANUAL` when it was confirmed by inspection rather than by a check that ran.
Every Required scenario carries a status; one without a status is an
unverified claim.

Use "complete" only when the requested outcome is genuinely complete and no
Required scenario is `FAIL`. Otherwise say it is not complete, and name what
remains and what blocks it.
