"""Project-local subscription hook setup, independent of the optional CLI stack."""
import argparse
import json
from pathlib import Path
import shutil
import sys

from .lite import manage_lite, START
from .subscriptions import codex_read, configuration, save

TARGETS = {
    "codex": (".codex/hooks.json", "codex"),
    "claude": (".claude/settings.local.json", "claude"),
    "antigravity": (".agents/hooks.json", "agy"),
}


def edit(data, agent, remove, auto_plan=False):
    """Merge exact handlers only. Refuse to take over a custom status line."""
    spec = configuration(agent, auto_plan=auto_plan)
    alternate = configuration(agent, auto_plan=not auto_plan)
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    if agent == "antigravity":
        if data.get("guardian") == spec["guardian"]:
            if remove:
                del data["guardian"]
            return True
        if data.get("guardian") == alternate["guardian"]:
            if remove:
                del data["guardian"]
            else:
                data.update(spec)
            return False
        if "guardian" in data:
            raise ValueError("existing guardian entry differs; review manually")
        if not remove:
            data.update(spec)
        return False

    complete = True
    if "statusLine" in spec:
        if data.get("statusLine") == spec["statusLine"]:
            if remove:
                del data["statusLine"]
        else:
            complete = False
            if not remove:
                if "statusLine" in data:
                    raise ValueError("custom statusLine preserved; see docs/SUBSCRIPTIONS.md")
                data["statusLine"] = spec["statusLine"]

    hooks = data.get("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("expected hooks to be an object")
    for event, additions in spec["hooks"].items():
        groups = hooks.get(event, [])
        if not isinstance(groups, list):
            raise ValueError(f"expected an array for {event}")
        for other in alternate["hooks"][event]:
            if other in groups:
                groups.remove(other)
                if not groups and remove:
                    del hooks[event]
        for item in additions:
            if item not in groups:
                complete = False
                if not remove:
                    hooks.setdefault(event, []).append(item)
            elif remove:
                groups.remove(item)
                if not groups:
                    del hooks[event]
    if hooks:
        data["hooks"] = hooks
    elif remove:
        data.pop("hooks", None)
    return complete


def codex_review(root, spec):
    """Report only exact Guardian handlers, never unrelated project hooks."""
    expected = {(event.lower(), rule["hooks"][0]["command"])
                for event, rules in spec["hooks"].items() for rule in rules}
    try:
        response = codex_read("hooks/list", {"cwds": [str(root)]})
        matches = [item for entry in response.get("data", [])
                   if Path(entry["cwd"]).resolve() == root for item in entry["hooks"]
                   if Path(item["sourcePath"]).resolve() == root / TARGETS["codex"][0]
                   and (item["eventName"].lower(), item.get("command")) in expected]
        seen = {(item["eventName"].lower(), item["command"]) for item in matches}
        if seen != expected:
            return "Codex hook trust unconfirmed"
        if any(not item["enabled"] for item in matches):
            return "Guardian hooks disabled in Codex"
        trusted = sum(item["trustStatus"] in ("trusted", "managed") for item in matches)
        if trusted == len(matches):
            return f"Codex trusts all {trusted} Guardian hooks"
        return f"Codex trusts {trusted}/{len(matches)} Guardian hooks. Review via /hooks or Review hooks."
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return "Codex hook trust unconfirmed"


def manage(root, agent, action, dry_run, auto_plan=False):
    relative, binary = TARGETS[agent]
    path = root / relative
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("refusing linked configuration path")
    available = shutil.which(binary)
    if action == "install" and not available:
        raise ValueError(f"{binary} missing from PATH; install the signed-in CLI first")
    if agent == "codex":
        guidance = root / "AGENTS.md"
        if guidance.is_file() and START in guidance.read_text():
            if action == "doctor":
                return "lite instructions present, no hook review required"
            if action == "uninstall":
                return manage_lite(root, action, dry_run)
            raise ValueError("Remove Lite first with guardian uninstall --lite for this project")
    data = json.loads(path.read_text()) if path.exists() else {}
    original = json.dumps(data)
    if action == "doctor":
        planning = edit(json.loads(original), agent, False, True)
        installed = planning or edit(data, agent, False)
        mode = " (auto-plan)" if planning else ""
        status = f"{'configured' if installed else 'not configured'}{mode}, {available or binary + ' missing from PATH'}"
        if installed and available and agent == "codex" and not dry_run:
            status += ". " + codex_review(root, configuration(agent, auto_plan=planning))
        return status
    edit(data, agent, action == "uninstall", auto_plan)
    if json.dumps(data) == original:
        return "unchanged"
    if not dry_run:
        save(path, data)
    return f"{'would ' if dry_run else ''}{action} {path}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["install", "doctor", "uninstall"])
    parser.add_argument("agents", nargs="*", help="codex claude antigravity (default: auto)")
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--auto-plan", action="store_true", help="Ask the existing agent to plan multi-step work")
    parser.add_argument("--lite", action="store_true", help="Use Codex AGENTS.md guidance without hooks")
    args = parser.parse_args(argv)
    root = args.project.resolve()
    if not root.is_dir():
        parser.error("choose an existing project directory")
    if args.lite:
        if args.auto_plan or args.agents not in ([], ["codex"]):
            parser.error("--lite supports only Codex without --auto-plan")
        try:
            print(manage_lite(root, args.action, args.dry_run))
            return 0
        except (ValueError, OSError) as exc:
            print(f"codex: {exc}", file=sys.stderr)
            return 1
    if set(args.agents) - TARGETS.keys():
        parser.error("choose codex, claude or antigravity")
    agents = args.agents or [a for a, (_, binary) in TARGETS.items()
                             if args.action != "install" or shutil.which(binary)]
    if not agents:
        parser.error("no supported CLI found; run ./guardian doctor")
    failed = False
    changed = False
    for agent in agents:
        try:
            result = manage(root, agent, args.action, args.dry_run, args.auto_plan)
            changed |= result != "unchanged"
            print(f"{agent}: {result}")
        except (OSError, ValueError) as error:
            failed = True
            print(f"{agent}: {error}", file=sys.stderr)
    if changed and args.action == "install" and not args.dry_run:
        print("Start a new session and review hook permissions for configured agents.")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
