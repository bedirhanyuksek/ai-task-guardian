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
saved revision. Untracked files are excluded. Recheck HEAD with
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
