# Protected workflow

Use the checkout launcher `./guardian`. Run `protect --help` for options.
Guardian creates an independent Git repository at a new sibling path, copies
the history reachable from the original HEAD, and sets no remote. Local edits,
untracked files, local settings and ignored dependencies are left behind.
Review and commit the baseline yourself. The original repository is never
merged or reset by Guardian.

## Decide what counts as done

Provide a trusted, offline acceptance check with `--check`. Choose tests that
cover the feature and important existing behavior. A successful exit is the
only evidence Guardian evaluates. An incomplete feature can pass a weak suite.
The command is split into arguments without a shell. Use a versioned script
for multiple checks. It runs in a fresh export of committed files without
.git, untracked files, installed project-local packages or submodule contents.
Use an absolute interpreter path if needed. The default timeout is 120 seconds
per check. Set `--timeout` in seconds when creating the copy.

Checks execute local code with your environment and permissions. Use only
trusted projects. Repository separation does not sandbox commands, external
services, databases or files outside the copy. Avoid tests with side effects,
network requests or model calls. Protecting the last revision requires local
disk and test time, even with no agent quota remaining.

## Require a usable feature

Add ordered acceptance checks when a passing general suite alone would
miss the requested behavior. Supply your own trusted commands. For example,
a task list must persist items before search is useful.

```bash
./guardian protect --project /path/to/app --check "python3 checks/base.py" \
  --milestone list "python3 checks/save_and_reload.py" \
  --milestone search "python3 checks/search_saved_items.py"
./guardian verified --project /path/to/app-guardian
./guardian deliver --project /path/to/app-guardian --output /path/to/app-ready
```

Each command runs in a separate fresh export of the same commit, including
at setup. Each has its own timeout. Checks stop at the first failure.
A pending feature is expected during development. The general check can
succeed while no feature is ready. Use lowercase IDs of up to 48 characters,
starting with a letter or digit and optionally containing underscores or
hyphens. Keep checks fast and use independent acceptance scripts when possible.

With milestones configured, delivery requires at least the first milestone.
The default is the latest passing commit for the highest stage ever reached.
If search later breaks, the prior working search version remains available.
Use `deliver --milestone list` with the same project and a new output path to
choose the latest passing list revision explicitly. This exports the entire
commit, including any unrelated changes. Review the result before sharing.
Only the configured checks establish acceptance. A plan status by itself
cannot advance a milestone.

### Use milestones with a subscription plan

Add `--agent codex --auto-plan` to the protect command to include the ordered
milestone IDs in the initial planning instruction. For a manual subscription
plan, use those IDs as step IDs and link every required prerequisite.
For example, the protected copy above could use this local plan:

```json
{"steps": [
  {"step_id":"storage", "quota_cost":{"*":8}},
  {"step_id":"list", "dependencies":["storage"], "quota_cost":{"*":9}},
  {"step_id":"search", "dependencies":["list"], "quota_cost":{"*":8}}
]}
```

The hook and `./guardian plan ... --project /path/to/app-guardian` consider
only the next milestone and its prerequisites together. Later work waits
until that milestone is marked completed and its check passed on the current
commit. A missing ID, inconsistent order, or mismatch between checks and plan
status pauses recommendations with mode `verification`. Check
`./guardian monitor --project /path/to/app-guardian` and correct the plan or
the code. The planner never commits changes or edits status flags. The hook
is advisory and requires an active client. Git delivery remains independently
available when the client stops. Use the protected repository root as the
working directory. The separate MCP task planner does not read these checks.

## Work in the copy

Open the printed path. Authorize small local commits if appropriate. For each
increment agree on an observable result, implement and test it, then commit just
the intended files. Keep generated hook settings out of commits. An optional
`--agent` installs subscription hooks in the copy after the baseline passes.
Review permissions in a new session. The first supported prompt or session
event at the root adds a short reminder once. Without the client hooks, the
Git check still works. The user or agent must actually make commits.

The copy's post-commit hook checks the committed tree, including the initial
baseline checked at setup. Only a passing descendant advances
`refs/guardian/verified`. A failed check does not undo the commit. Git can
return success even if its post-commit check fails. Inspect
`.git/guardian/last-check.log` and run `./guardian verified --project PATH`
from the Guardian checkout. This compares HEAD and tracked edits against the
default delivery and reports each configured milestone. Untracked files are excluded. Recheck HEAD with
`./guardian verify --project PATH`. If the baseline failed, no revision is
available until verification succeeds. A failed setup can leave a copy on
disk. Guardian never overwrites it.

Keep this Guardian checkout and interpreter in place for the local hook.
Standard commits trigger verification. Disabled hooks, history rewrites and
uncommitted edits can leave the saved revision behind. A failed or interrupted
check keeps the prior revision. Deliver it with `./guardian deliver --project
PATH --output NEW_PATH` to create a separate Git checkout including its
history. Delivery does not re-run tests or publish changes. Review before
sharing. The draft stays in the working copy.

## Does protection beat a careful prompt?

Run `python3 examples/compare_interruptions.py` (or add `--json`). The script
uses temporary Git repositories and the actual protection hook. It scripts
the actions a prompt might elicit. No agent reads a prompt, and no subscription
quota is consumed or measured. The four observations are snapshots along a
single sequence per workflow. No recovery instructions run before scoring.

The task adds two commands. After the first works, an unfinished import
breaks the app. A local helper then fixes the app but is omitted from the
second commit. Finally the helper is committed. All four working trees show
the same sequence of usable new commands (1, broken, 2, 2).

| Workflow | Clean delivery after first command | Mid-edit | Missing file | Repaired | Check attempts |
|---|---:|---:|---:|---:|---:|
| Test and commit once at the end | 0 | 0 | 0 | 2 | 1 |
| Test locally and commit each increment | 1 | 1 | Broken | 2 | 3 |
| Also test a fresh clone and tag passing commits | 1 | 1 | 1 | 2 | 6 |
| Incremental commits with Guardian protection | 1 | 1 | 1 | 2 | 7 |

Zero means the baseline still passes. Delivery uses HEAD for the first two
workflows, the last passing tag for the third, and Guardian's verified export
for the fourth. Earlier commits remain manually recoverable in Git. The tag
workflow assumes a known good baseline. Guardian checks it at setup. Local
timing includes setup, edits, commits and workflow checks, excluding scoring
and delivery exports. Durations vary with storage, Git and the test suite.

The missing-file case illustrates why checking the commit matters. A careful
Git workflow matches Guardian here. Guardian automates the repeated checks
while its hook is enabled. It still needs commits, and running the same large
suite twice per increment may be expensive. This replay cannot establish how
often an agent follows instructions, saves quota or completes more work.

### Follow-up with real agents

Use equivalent disposable copies, the same model, permissions, starting
revision and independent acceptance tests. Authorize local commits equally.
Compare the task alone, the task with the following instruction, and the task
with Guardian planning and protection enabled.

> Work in independently usable increments. Adapt scope to remaining quota,
> reserve time for checks and commit each passing increment. Test each commit
> in a fresh checkout and tag the last passing revision before starting more.

Rotate order over repeated runs. Give each run comparable starting quota,
avoid concurrent account use and discard windows spanning a reset. Interrupt
at predefined elapsed times without a closing prompt. Record usable outcomes
in a clean delivery, time to recover it, elapsed check time, and each quota
window's change separately. Report unknown or rounded readings explicitly.
Include setup and planning overhead. Compare against the careful instruction
before claiming improved completion or lower consumption.
