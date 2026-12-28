"""Smoke-test installed Codex hooks with a synthetic event and a sample agent plan."""
import json
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import uuid

launcher = Path(__file__).resolve().parents[1] / "guardian"


def preview():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        subprocess.run([launcher, "install", "codex", "--auto-plan", "--project", root], check=True)
        hooks = json.loads((root / ".codex/hooks.json").read_text())["hooks"]
        payload = json.dumps({"cwd": str(root), "session_id": str(uuid.uuid4())})

        def fire(event):
            command = hooks[event][0]["hooks"][0]["command"]
            output = subprocess.check_output(shlex.split(command), input=payload, text=True, cwd=root)
            return json.loads(output).get("hookSpecificOutput", {}).get("additionalContext", "")

        intro = fire("UserPromptSubmit")
        match = re.search(r"\.guardian/plans/[a-f0-9]+\.json", intro)
        if not match:
            raise SystemExit("No planning guidance. Check quota and the configured hook.")
        plan = root / match.group()
        plan.parent.mkdir(parents=True)
        plan.write_text(Path(__file__).with_name("subscription_plan.json").read_text())
        guidance = fire("PostToolUse")
        print(guidance)
        if "next: " not in guidance:
            raise SystemExit("No step admitted. Check live readings and sample costs.")
        if fire("PostToolUse"):
            raise SystemExit("Unexpected duplicate guidance")


if __name__ == "__main__":
    preview()
