"""Compare scripted Git workflows at identical interruption points, offline."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from task_guardian import protected as guard

# Each feature exposes a command. A missing import breaks even the old commands.
BASE = 'commands = {"echo": str}\n'
FIRST = BASE + 'commands["upper"] = str.upper\n'
SECOND = FIRST + 'from helper import reverse\ncommands["reverse"] = reverse\n'
CHECK = """import sys
from pathlib import Path
if len(sys.argv) > 1:
    with Path(sys.argv[1]).open("a") as log:
        log.write("check\\n")
from app import commands
expected = {"echo": "Ab", "upper": "AB", "reverse": "bA"}
if "echo" not in commands or any(fn("Ab") != expected[k] for k, fn in commands.items()):
    sys.exit(1)
print(len(commands) - 1)
"""
PYTHON = [sys.executable, "-B", "-S", "check.py"]


def commit(root, label, *files):
    guard.git(root, "add", *files)
    guard.git(root, "commit", "-qm", label)


def checkout(repo, ref, target):
    guard.git(repo, "clone", "-q", "--no-local", str(repo), str(target))
    guard.git(target, "checkout", "-q", "--detach", ref)


def score(root):
    result = subprocess.run(PYTHON, cwd=root, capture_output=True, text=True)
    return None if result.returncode else int(result.stdout)


def run(folder, source, policy):
    work = folder / "work"
    log = folder / "checks"
    check = [*PYTHON, str(log)]
    rows = []
    elapsed = 0.0
    started = perf_counter()
    if policy == "guardian":
        guard.protect(source, work, check, 10)
    else:
        checkout(source, "HEAD", work)
    if policy == "clean-git":
        guard.git(work, "tag", "last-good")

    def milestone(label, *files):
        if policy == "batch" and label != "fixed":
            return
        subprocess.run(check, cwd=work, capture_output=True, check=True)
        commit(work, label, *files)
        if policy == "clean-git":
            candidate = folder / label
            checkout(work, "HEAD", candidate)
            if subprocess.run(check, cwd=candidate, capture_output=True).returncode == 0:
                guard.git(work, "tag", "-f", "last-good")

    def observe(stage):
        nonlocal elapsed, started
        elapsed += perf_counter() - started
        # Measurement copies never feed back into the scripted agent's actions.
        output = folder / ("output-" + stage)
        if policy == "guardian":
            guard.deliver(work, output)
        else:
            checkout(work, "last-good" if policy == "clean-git" else "HEAD", output)
        rows.append({"stage": stage, "working": score(work), "delivery": score(output)})
        started = perf_counter()

    app = work / "app.py"
    app.write_text(FIRST)
    milestone("upper", "app.py")
    observe("first-feature")
    app.write_text(SECOND)
    observe("mid-edit")
    (work / "helper.py").write_text("def reverse(value): return value[::-1]\n")
    # The working test passes, but helper.py is accidentally omitted from Git.
    milestone("reverse", "app.py")
    observe("before-repair")
    milestone("fixed", "app.py", "helper.py")
    observe("finished")
    return {"policy": policy, "rows": rows, "checks": len(log.read_text().splitlines()),
            "local_ms": round(elapsed * 1000)}


def compare():
    with tempfile.TemporaryDirectory(prefix="guardian-trial-") as tmp:
        home = Path(tmp).resolve()
        # No personal Git config, signing, hooks or real identity in the fixture.
        env = dict(guard.clean_env(), HOME=tmp, XDG_CONFIG_HOME=tmp)
        with patch.dict(os.environ, env, clear=True), redirect_stdout(io.StringIO()):
            (home / ".gitconfig").write_text("[user]\n name = Trial\n email = trial@example.invalid\n")
            source = home / "source"
            source.mkdir()
            guard.git(source, "init", "-q")
            (source / "app.py").write_text(BASE)
            (source / "check.py").write_text(CHECK)
            commit(source, "baseline", "app.py", "check.py")
            results = []
            for policy in ("batch", "increments", "clean-git", "guardian"):
                folder = home / policy
                folder.mkdir()
                results.append(run(folder, source, policy))
            return results


if __name__ == "__main__":
    results = compare()
    if "--json" in sys.argv:
        print(json.dumps(results))
    else:
        print("Scripted interruption replay | No model or quota measurement")
        print("Working tree / clean delivery: number of usable new commands, X = failed check")
        print("Workflow       First   Mid-edit  Omitted file  Fixed    Checks  Local ms")
        for result in results:
            def cell(value):
                return "X" if value is None else str(value)
            pairs = [cell(r["working"]) + "/" + cell(r["delivery"]) for r in result["rows"]]
            print("{:<15}{:<8}{:<10}{:<14}{:<9}{:<8}{}".format(
                result["policy"], *pairs, result["checks"], result["local_ms"]))
