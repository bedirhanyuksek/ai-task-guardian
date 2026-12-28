"""Optional Codex project guidance without lifecycle hooks."""
import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile

START = "<!-- ai-task-guardian:lite -->"
END = "<!-- /ai-task-guardian:lite -->"


def instructions():
    script = Path(__file__).with_name("subscriptions.py").resolve()
    command = shlex.join([sys.executable, str(script), "codex", "advise"])
    if any(c in command for c in "\r\n`"):
        raise ValueError("Unsupported characters in Guardian installation path")
    return (
        f"\n\n{START}\n"
        f"For multi-step coding work, if permitted, run `{command}` before starting "
        "and before expensive milestones. Use the quota guidance to prioritize usable, "
        "tested increments. Report any unmet requirements. Skip for questions and small edits.\n"
        f"{END}\n"
    )


def manage_lite(root, action, dry_run):
    path = root / "AGENTS.md"
    if path.is_symlink():
        raise ValueError("Refusing linked AGENTS.md")
    original = path.read_bytes().decode("utf-8") if path.exists() else ""
    block = instructions()
    installed = block in original
    if original.count(START) != int(installed) or original.count(END) != int(installed):
        raise ValueError("Guardian instructions differ. Review AGENTS.md manually.")
    if action == "doctor":
        return "lite instructions present" if installed else "lite not installed"
    if action == "install":
        if not shutil.which("codex"):
            raise ValueError("Signed-in Codex CLI required on PATH")
        if (root / "AGENTS.override.md").exists():
            raise ValueError("AGENTS.override.md may shadow AGENTS.md. Installation skipped.")
        hooks = root / ".codex/hooks.json"
        if hooks.exists() and "task_guardian/subscriptions.py" in hooks.read_text():
            raise ValueError("Guardian hooks already configured. Keeping the existing setup.")
        updated = original if installed else original + block
    else:
        updated = original.replace(block, "")
    if original == updated:
        return "unchanged"
    if dry_run:
        return f"would {action} Lite in {path}"
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as stream:
        stream.write(updated.encode("utf-8"))
    tmp = Path(stream.name)
    try:
        if path.exists():
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return f"Lite {action} complete in {path}"
