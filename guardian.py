"""Run Guardian from a checkout with Python 3.11+ and no extra packages."""
from pathlib import Path
import runpy
import sys


def main():
    if sys.version_info < (3, 11):
        sys.exit("Guardian requires Python 3.11 or newer.")
    root = Path(__file__).resolve().parent
    sys.path.insert(0, str(root / "src"))
    action = sys.argv[1] if len(sys.argv) > 1 else "--help"
    args = sys.argv[2:]
    command = r".\guardian.cmd" if sys.platform == "win32" else "python guardian.py"
    if action in ("--help", "-h"):
        print(f"""Guardian · subscription-aware coding plans

  {command} demo                       Play the offline example
  {command} start PATH --dry-run       Preview setup
  {command} start PATH                 Enable automatic planning
  {command} monitor --project PATH --watch
  {command} doctor --project PATH
  {command} uninstall --project PATH

Other commands: install, plan, open, dashboard. Use COMMAND --help for options.""")
        return
    if action == "demo":
        sys.argv = ["replay_quota.py", *(args or ["--watch"])]
        runpy.run_path(str(root / "examples/replay_quota.py"), run_name="__main__")
    elif action in ("start", "install", "doctor", "uninstall"):
        from task_guardian import hook_setup
        return hook_setup.main([action, *args])
    elif action == "monitor":
        from task_guardian import monitor
        return monitor.main(args)
    elif action in ("open", "dashboard"):
        from task_guardian import dashboard
        return dashboard.main((["--open"] if action == "open" else []) + args)
    elif action == "plan":
        from task_guardian import quota_plan
        sys.argv = ["guardian.py plan", *args]
        return quota_plan.main()
    else:
        sys.exit(f"Unknown command. Run {command} --help.")


if __name__ == "__main__":
    sys.exit(main())
