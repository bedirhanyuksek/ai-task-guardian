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
    if action in ("--help", "-h"):
        print("""Guardian · subscription-aware coding plans

  python guardian.py demo                       Play the offline example
  python guardian.py start PATH --dry-run       Preview setup
  python guardian.py start PATH                 Enable automatic planning
  python guardian.py monitor --project PATH --watch
  python guardian.py doctor --project PATH
  python guardian.py uninstall --project PATH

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
        sys.exit("Unknown command. Run python guardian.py --help.")


if __name__ == "__main__":
    sys.exit(main())
