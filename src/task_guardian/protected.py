"""Keep a locally verified Git revision independently of the model lifecycle."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

VERIFIED = "refs/guardian/verified"


def clean_env():
    # Git passes the committing repository's index and other paths to hooks.
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def git(root, *args, optional=False, env=None):
    proc = subprocess.run(["git", *args], cwd=root, env=env or clean_env(),
                          capture_output=True, text=True)
    if proc.returncode:
        if optional:
            return ""
        raise ValueError(proc.stderr.strip() or "Git command failed")
    return proc.stdout.strip()


def revision(root, ref):
    return git(root, "rev-parse", "--verify", ref + "^{commit}", optional=True)


def verify(root):
    meta = root / ".git" / "guardian"
    with (meta / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        settings = json.loads((meta / "settings.json").read_text())
        head = revision(root, "HEAD")
        old = revision(root, VERIFIED)
        if not head:
            raise ValueError("No commit to verify")
        if old and git(root, "merge-base", old, head, optional=True) != old:
            raise ValueError("Divergent history. Preserving the last verified revision.")
        # Export only the exact committed tree. A local fix or generated file in
        # the agent's working directory must never make a broken commit pass.
        with tempfile.TemporaryDirectory(prefix="guardian-check-") as tmp:
            tree = Path(tmp) / "source"
            tree.mkdir()
            env = dict(clean_env(), GIT_INDEX_FILE=str(Path(tmp) / "index"))
            git(root, "read-tree", head, env=env)
            git(root, "checkout-index", "--all", f"--prefix={tree}/", env=env)
            with (meta / "last-check.log").open("w") as log:
                print(head, file=log, flush=True)
                result = subprocess.run(settings["check"], cwd=tree, env=clean_env(),
                                        stdin=subprocess.DEVNULL, stdout=log,
                                        stderr=subprocess.STDOUT, timeout=settings["timeout"])
        if result.returncode:
            raise ValueError(f"Check failed for {head[:10]}. See {meta / 'last-check.log'}")
        if head != revision(root, "HEAD"):
            raise ValueError("HEAD changed during verification. Skipping promotion.")
        git(root, "update-ref", VERIFIED, head, old or "0" * len(head))
        print(f"Guardian verified {head[:10]}")


def protect(source, target, check, timeout):
    if not check or timeout <= 0:
        raise ValueError("Provide a check command and positive timeout")
    if Path(git(source, "rev-parse", "--show-toplevel")).resolve() != source:
        raise ValueError("Choose the repository root")
    head = revision(source, "HEAD")
    if not head:
        raise ValueError("Create a reviewed baseline commit first. Guardian never stages files.")
    if target.is_relative_to(source):
        raise ValueError("Place the protected copy outside the original repository")
    if git(source, "status", "--porcelain"):
        print("Only HEAD will be copied. Uncommitted files stay in the original.", file=sys.stderr)
    target.mkdir(mode=0o700)
    git(target, "init", "-q", "-b", "guardian-work")
    if git(target, "config", "--get", "core.hooksPath", optional=True):
        raise ValueError("Custom Git hooks path detected. Refusing to replace it.")
    git(target, "fetch", "--no-tags", str(source), head)
    git(target, "checkout", "-q", "-B", "guardian-work", head)
    meta = target / ".git" / "guardian"
    meta.mkdir(mode=0o700)
    (meta / "settings.json").write_text(json.dumps({"check": check, "timeout": timeout}))
    hook = target / ".git" / "hooks" / "post-commit"
    hook.parent.mkdir(exist_ok=True)
    command = shlex.join([sys.executable, str(Path(__file__).resolve()), "verify"])
    with hook.open("x") as f:
        f.write(f"#!/bin/sh\nexec {command}\n")
    hook.chmod(0o700)
    print(f"Isolated copy: {target}", flush=True)
    verify(target)


def deliver(root, target):
    safe = revision(root, VERIFIED)
    if not safe:
        raise ValueError("No verified revision available")
    if target.is_relative_to(root):
        raise ValueError("Choose a new directory outside the protected copy")
    target.mkdir(mode=0o700)
    git(target, "init", "-q", "-b", "delivery")
    git(target, "fetch", "--no-tags", str(root), safe)
    git(target, "checkout", "-q", "-B", "delivery", safe)
    print(f"Delivered {safe[:10]} to {target}")


def report(root):
    head, safe = revision(root, "HEAD"), revision(root, VERIFIED)
    print(f"Last verified: {safe or 'none'}")
    print(f"Current HEAD: {head or 'none'}")
    dirty = git(root, "status", "--porcelain", "--untracked-files=no")
    if dirty:
        print("Tracked files have uncommitted edits.")
    print("Untracked files are never covered by verification.")
    return 0 if safe and head == safe and not dirty else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    start = commands.add_parser("protect")
    start.add_argument("--check", required=True, help="Local command run in a fresh committed tree")
    start.add_argument("--agent", choices=["codex", "claude", "antigravity"], action="append")
    start.add_argument("--auto-plan", action="store_true")
    start.add_argument("--output", type=Path)
    start.add_argument("--timeout", type=int, default=120)
    export = commands.add_parser("deliver")
    export.add_argument("--output", type=Path, required=True)
    for cmd in (start, export, commands.add_parser("verify"), commands.add_parser("verified")):
        cmd.add_argument("--project", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    root = args.project.resolve()
    try:
        if args.action == "protect":
            if args.auto_plan and not args.agent:
                parser.error("--auto-plan requires --agent")
            target = args.output or root.with_name(root.name + "-guardian")
            protect(root, target.resolve(), shlex.split(args.check), args.timeout)
            if args.agent:
                sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
                from task_guardian.hook_setup import main as install
                options = ["--auto-plan"] if args.auto_plan else []
                return install(["install", *args.agent, "--project", str(target), *options])
        elif args.action == "deliver":
            deliver(root, args.output.resolve())
        elif args.action == "verified":
            return report(root)
        else:
            verify(root)
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"Guardian: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
