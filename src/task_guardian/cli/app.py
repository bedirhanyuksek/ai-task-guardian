"""Command-line interface for initializing, monitoring, checkpointing, and resuming tasks."""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import typer

from task_guardian.checkpoint.manager import CheckpointManager
from task_guardian.checkpoint.store import CheckpointStore
from task_guardian.core.config import GuardianConfig
from task_guardian.core.enums import ExecutionMode
from task_guardian.core.exceptions import GuardianError
from task_guardian.core.models import Checkpoint, ResourceSnapshot, TaskStep, VerificationResult
from task_guardian.engine.adaptive_engine import AdaptiveExecutionEngine, StepExecutionOutcome
from task_guardian.engine.shutdown import build_shutdown_report
from task_guardian.mcp.installer import build_mcp_server_entry, install_mcp_for_clients
from task_guardian.providers.anthropic import AnthropicProvider
from task_guardian.providers.base import ProviderAdapter
from task_guardian.providers.mock_provider import MockProvider
from task_guardian.providers.openai import OpenAIProvider
from task_guardian.recovery.loader import RecoveryLoader
from task_guardian.resource_manager.tracker import ResourceTracker
from task_guardian.task_planner.planner import TaskPlanner
from task_guardian.verification.runner import VerificationRunner

app = typer.Typer(
    name="guardian",
    help="AI Task Guardian — Adaptive AI Execution & Intelligent Task Completion Engine",
    no_args_is_help=True,
)


@app.command("start")
def start_project(project: Path = typer.Argument(Path(".")),
                  agent: Optional[str] = typer.Option(None, "--agent"),
                  dry_run: bool = typer.Option(False, "--dry-run")) -> None:
    """Set up automatic planning and check the project hooks."""
    from task_guardian.hook_setup import TARGETS, start
    if agent is not None and agent not in TARGETS:
        raise typer.BadParameter("choose codex, claude or antigravity")
    raise typer.Exit(start(project, agent, dry_run=dry_run))


@app.command("open")
def open_dashboard(project: Optional[Path] = typer.Option(None, "--project"),
                   port: int = typer.Option(8765, "--port")) -> None:
    """Launch the local dashboard in your browser."""
    from task_guardian.dashboard import main
    main(["--open", "--port", str(port)] + (["--project", str(project)] if project else []))


@app.command("monitor")
def monitor(project: Path = typer.Option(Path.cwd(), "--project"),
            watch: bool = typer.Option(False, "--watch"),
            audit: bool = typer.Option(False, "--audit"),
            session: Optional[str] = typer.Option(None, "--session")) -> None:
    """View the latest local subscription observations."""
    from task_guardian.monitor import main
    main(["--project", str(project)] + (["--watch"] if watch else [])
         + (["--audit"] if audit else []) + (["--session", session] if session else []))


@app.command("install", help="Install local subscription hooks for detected or named agents.")
@app.command("uninstall", help="Remove Guardian subscription hooks from this project.")
@app.command("doctor", help="Check subscription hook configuration and client paths.")
def subscription_setup(
    ctx: typer.Context,
    agents: Optional[list[str]] = typer.Argument(None, help="codex claude antigravity"),
    project: Path = typer.Option(Path.cwd(), "--project"),
    dry_run: bool = typer.Option(False, "--dry-run"),
    auto_plan: bool = typer.Option(False, "--auto-plan"),
    limited: bool = typer.Option(False, "--limited"),
) -> None:
    from task_guardian.hook_setup import main

    args = [ctx.info_name, *(agents or []), "--project", str(project)]
    if dry_run:
        args.append("--dry-run")
    if auto_plan:
        args.append("--auto-plan")
    if limited:
        args.append("--limited")
    raise typer.Exit(main(args))


@app.command()
def init(
    project_root: Path = typer.Option(Path.cwd(), help="Target project directory."),
    budget: int = typer.Option(100_000, help="Default session token budget."),
) -> None:
    """Initialize .guardian state directory and SQLite database."""
    config = GuardianConfig(project_root=project_root.resolve(), session_budget_tokens=budget)
    config.checkpoints_dir.mkdir(parents=True, exist_ok=True)
    CheckpointStore(config.db_path)
    typer.echo(f"Initialized AI Task Guardian at {config.state_dir}")


@app.command()
def status(
    project_root: Path = typer.Option(Path.cwd(), help="Target project directory."),
    session_id: Optional[str] = typer.Option(None, help="Filter by session ID."),
) -> None:
    """Show the latest checkpoint status and remaining work."""
    config = GuardianConfig(project_root=project_root.resolve())
    loader = RecoveryLoader(config)
    try:
        outcome = loader.load_latest(session_id=session_id)
    except GuardianError as exc:
        typer.echo(f"Status unavailable: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    ckpt = outcome.checkpoint
    typer.echo(f"Session: {ckpt.session_id} | Checkpoint: {ckpt.checkpoint_id}")
    typer.echo(f"Mode: {ckpt.execution_mode.value} | State: {ckpt.execution_state}")
    typer.echo(
        f"Steps: {len(ckpt.completed_steps)} completed, {len(ckpt.pending_steps)} pending"
    )
    if ckpt.resource_snapshot.remaining_tokens is not None:
        typer.echo(
            f"Remaining tokens: {ckpt.resource_snapshot.remaining_tokens} "
            f"(reserve: {ckpt.resource_snapshot.shutdown_reserve_tokens})"
        )
    else:
        typer.echo("Remaining tokens: unknown (estimated mode)")


@app.command()
def checkpoint(
    project_root: Path = typer.Option(Path.cwd(), help="Target project directory."),
    session_id: str = typer.Option("manual", help="Session identifier."),
    task_id: str = typer.Option("manual_task", help="Task identifier."),
    description: str = typer.Option("Manual checkpoint", help="Task description."),
) -> None:
    """Create a manual verifiable checkpoint with current Git snapshot."""
    config = GuardianConfig(project_root=project_root.resolve())
    manager = CheckpointManager(config)
    store = CheckpointStore(config.db_path)
    seq = len(store.list_checkpoints(session_id=session_id)) + 1

    ckpt = Checkpoint(
        checkpoint_id=f"ckpt_{seq:04d}",
        session_id=session_id,
        task_id=task_id,
        task_description=description,
        execution_mode=ExecutionMode.NORMAL,
        execution_state="manual_checkpoint",
        next_recommended_action="Resume or continue execution",
        resume_instructions=f"guardian resume --session-id {session_id}",
        resource_snapshot=ResourceSnapshot(session_budget_tokens=config.session_budget_tokens),
    )
    sealed = manager.save(ckpt)
    typer.echo(f"Saved {sealed.checkpoint_id} (sha256={sealed.checksum_sha256[:12]}...)")


def _build_provider(provider_name: str, model: Optional[str] = None) -> ProviderAdapter:
    normalized = provider_name.strip().lower()
    if normalized == "mock":
        return MockProvider(tokens_per_step=3_000)
    if normalized == "openai":
        return OpenAIProvider(model=model or "gpt-4o")
    if normalized == "anthropic":
        return AnthropicProvider(model=model or "claude-sonnet-4-20250514")
    raise typer.BadParameter(f"Unknown provider '{provider_name}'. Choose mock, openai, or anthropic.")


def _load_plan(plan_path: Path) -> tuple[str, str, list[TaskStep]]:
    if not plan_path.exists():
        raise typer.BadParameter(f"Plan file not found: {plan_path}")
    try:
        raw = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise typer.BadParameter(f"Invalid JSON in plan file {plan_path}: {exc}") from exc

    if isinstance(raw, list):
        task_id = plan_path.stem
        task_description = f"Execute plan from {plan_path.name}"
        raw_steps = raw
    elif isinstance(raw, dict) and isinstance(raw.get("steps"), list):
        task_id = str(raw.get("task_id") or plan_path.stem)
        task_description = str(raw.get("task_description") or f"Execute plan from {plan_path.name}")
        raw_steps = raw["steps"]
    else:
        raise typer.BadParameter(
            "Plan JSON must be a list of steps or an object with a 'steps' list."
        )

    steps = [TaskStep.model_validate(item) for item in raw_steps]
    if not steps:
        raise typer.BadParameter("Plan contains no steps.")
    return task_id, task_description, steps


def _make_provider_executor(
    provider: ProviderAdapter,
    *,
    verify_runner: VerificationRunner | None = None,
    run_pytest: bool = False,
    build_cmd: Optional[str] = None,
    lint_cmd: Optional[str] = None,
    simulate_passing_tests: bool = False,
):
    def executor(step: TaskStep, mode: ExecutionMode) -> StepExecutionOutcome:
        resp = provider.execute_step(step, mode)
        if verify_runner is not None and (run_pytest or build_cmd or lint_cmd):
            verification = verify_runner.run_suite(
                run_pytest=run_pytest,
                build_cmd=build_cmd,
                lint_cmd=lint_cmd,
            )
            success = verification.is_success
        elif simulate_passing_tests:
            verification = VerificationResult(tests_passed=3, tests_failed=0, build_status="passed")
            success = True
        else:
            verification = VerificationResult(
                build_status="not_run",
                summary="Verification not run (pass --verify-pytest to run pytest)",
            )
            success = True

        return StepExecutionOutcome(
            success=success,
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            cached_tokens=resp.cached_tokens,
            verification=verification,
            confidence=resp.confidence,
            provider_remaining_tokens=resp.provider_remaining_tokens,
            rate_limit_remaining=resp.rate_limit_remaining,
            rate_limit_limit=resp.rate_limit_limit,
            rate_limit_reset_at=resp.rate_limit_reset_at,
        )

    return executor


@app.command()
def run(
    plan: Path = typer.Option(..., "--plan", help="Path to JSON task plan file."),
    project_root: Path = typer.Option(Path.cwd(), help="Target project directory."),
    session_id: Optional[str] = typer.Option(None, help="Session ID (auto-generated if omitted)."),
    provider: str = typer.Option("mock", help="Provider adapter: mock, openai, or anthropic."),
    model: Optional[str] = typer.Option(None, help="Optional model override for openai/anthropic."),
    budget: int = typer.Option(100_000, help="Session token budget."),
    verify_pytest: bool = typer.Option(False, "--verify-pytest", help="Run pytest after each step."),
    build_cmd: Optional[str] = typer.Option(None, help="Optional build command to run after each step."),
    lint_cmd: Optional[str] = typer.Option(None, help="Optional lint command to run after each step."),
) -> None:
    """Execute a JSON task plan adaptively with checkpointing and safe shutdown."""
    resolved_root = project_root.resolve()
    task_id, task_description, steps = _load_plan(plan.resolve())
    adapter = _build_provider(provider, model=model)
    if not isinstance(adapter, MockProvider) and any(s.verification_required for s in steps):
        if not (verify_pytest or build_cmd or lint_cmd):
            raise typer.BadParameter("Required checks need --verify-pytest, --build-cmd or --lint-cmd")
    sid = session_id or f"run_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"

    config = GuardianConfig(project_root=resolved_root, session_budget_tokens=budget)
    manager = CheckpointManager(config)
    tracker = ResourceTracker(config, provider_name=adapter.name)
    engine = AdaptiveExecutionEngine(
        config=config,
        session_id=sid,
        task_id=task_id,
        task_description=task_description,
        planner=TaskPlanner(steps),
        tracker=tracker,
        checkpoint_callback=lambda c: manager.save(c, capture_git=True),
    )

    any_verification = verify_pytest or build_cmd is not None or lint_cmd is not None
    verify_runner = VerificationRunner(resolved_root) if any_verification else None
    try:
        _, rep = engine.run(
            _make_provider_executor(
                adapter,
                verify_runner=verify_runner,
                simulate_passing_tests=isinstance(adapter, MockProvider),
                run_pytest=verify_pytest,
                build_cmd=build_cmd,
                lint_cmd=lint_cmd,
            )
        )
    except GuardianError as exc:
        typer.echo(f"Run failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(f"Session: {rep.session_id}")
    typer.echo(rep.headline)
    typer.echo(rep.details)
    typer.echo(rep.honest_status_note)


@app.command()
def resume(
    project_root: Path = typer.Option(Path.cwd(), help="Target project directory."),
    session_id: Optional[str] = typer.Option(None, help="Session ID to resume."),
    execute: bool = typer.Option(
        False, "--execute", help="Continue executing remaining steps using MockProvider."
    ),
    budget: Optional[int] = typer.Option(
        None, help="Override session token budget when resuming with --execute."
    ),
    carry_over_usage: bool = typer.Option(
        False, help="Carry over prior token usage from the checkpoint snapshot."
    ),
) -> None:
    """Verify and display resume instructions, or continue execution with --execute."""
    resolved_root = project_root.resolve()
    base_config = GuardianConfig(project_root=resolved_root)
    loader = RecoveryLoader(base_config)
    try:
        outcome = loader.load_latest(session_id=session_id)
    except GuardianError as exc:
        typer.echo(f"Resume failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    if outcome.recovered_from_fallback:
        typer.echo("Warning: Latest checkpoint was corrupted; recovered from earlier valid checkpoint.")
    ckpt = outcome.checkpoint
    typer.echo(f"Resuming from {ckpt.checkpoint_id} (session={ckpt.session_id})")

    if not execute:
        typer.echo(f"Instructions: {ckpt.resume_instructions}")
        typer.echo(f"Next recommended action: {ckpt.next_recommended_action}")
        return

    if not ckpt.pending_steps:
        typer.echo("All steps are already completed; nothing left to execute.")
        return

    if ckpt.resource_snapshot.provider_name != "mock":
        raise typer.BadParameter("--execute is a simulation only. Resume non-mock work in its original client.")

    resume_budget = budget or ckpt.resource_snapshot.session_budget_tokens or base_config.session_budget_tokens
    resume_config = GuardianConfig(project_root=resolved_root, session_budget_tokens=resume_budget)
    manager = CheckpointManager(resume_config)
    engine = AdaptiveExecutionEngine.from_checkpoint(
        ckpt,
        config=resume_config,
        checkpoint_callback=lambda c: manager.save(c, capture_git=True),
        carry_over_usage=carry_over_usage,
    )
    provider = MockProvider(tokens_per_step=3_000)
    _, rep = engine.run(_make_provider_executor(provider, simulate_passing_tests=True))
    typer.echo(rep.headline)
    typer.echo(rep.details)
    typer.echo(rep.honest_status_note)


@app.command()
def report(
    project_root: Path = typer.Option(Path.cwd(), help="Target project directory."),
    session_id: Optional[str] = typer.Option(None, help="Session ID to report."),
) -> None:
    """Print an honest Safe Shutdown / completion report for the latest checkpoint."""
    config = GuardianConfig(project_root=project_root.resolve())
    loader = RecoveryLoader(config)
    try:
        outcome = loader.load_latest(session_id=session_id)
    except GuardianError as exc:
        typer.echo(f"Report unavailable: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    rep = build_shutdown_report(outcome.checkpoint)
    typer.echo(rep.headline)
    typer.echo("")
    typer.echo(rep.details)
    typer.echo("")
    typer.echo(rep.honest_status_note)


@app.command()
def demo(
    project_root: Path = typer.Option(Path.cwd(), help="Target project directory."),
    budget: int = typer.Option(12_000, help="Simulated token budget to demonstrate adaptive shutdown."),
) -> None:
    """Run an offline adaptive execution demo using MockProvider."""
    config = GuardianConfig(project_root=project_root.resolve(), session_budget_tokens=budget)
    manager = CheckpointManager(config)
    provider = MockProvider(tokens_per_step=3_000)
    tracker = ResourceTracker(config, provider_name=provider.name)
    steps = [
        TaskStep(step_id="step_1", title="Analyze architecture", estimated_tokens=3_000),
        TaskStep(step_id="step_2", title="Implement module", dependencies=["step_1"], estimated_tokens=3_000),
        TaskStep(step_id="step_3", title="Run test suite", dependencies=["step_2"], estimated_tokens=3_000),
    ]
    engine = AdaptiveExecutionEngine(
        config=config,
        session_id="demo_session",
        task_id="demo_task",
        task_description="Demonstrate adaptive execution and safe shutdown",
        planner=TaskPlanner(steps),
        tracker=tracker,
        checkpoint_callback=lambda c: manager.save(c, capture_git=True),
    )

    _, rep = engine.run(_make_provider_executor(provider, simulate_passing_tests=True))
    typer.echo(rep.headline)
    typer.echo(rep.details)
    typer.echo(rep.honest_status_note)


@app.command()
def mcp() -> None:
    """Start the AI Task Guardian MCP stdio server."""
    from task_guardian.mcp.server import run_stdio_server

    run_stdio_server()


@app.command("mcp-config")
def mcp_config(
    project_root: Path = typer.Option(Path.cwd(), help="Path to ai-task-guardian repository."),
) -> None:
    """Print ready-to-paste MCP server JSON configuration for IDE/agent clients."""
    config = {"mcpServers": {"ai-task-guardian": build_mcp_server_entry(project_root)}}
    typer.echo(json.dumps(config, indent=2))


@app.command("install-mcp")
def install_mcp(
    project_root: Path = typer.Option(Path.cwd(), help="Path to ai-task-guardian repository."),
    client: str = typer.Option(
        "auto",
        help="Target client: auto, all, antigravity, cursor, claude-code, or claude-desktop.",
    ),
    config_path: Optional[Path] = typer.Option(
        None, help="Explicit MCP JSON config file path to update."
    ),
) -> None:
    """Automatically register ai-task-guardian in IDE/agent MCP config files."""
    try:
        installed = install_mcp_for_clients(
            project_root.resolve(),
            client=client,
            config_path=config_path,
        )
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        typer.echo(f"MCP install failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    if not installed:
        typer.echo(
            "No existing MCP client directories detected. Pass --client antigravity|cursor|claude-code or --config-path."
        )
        raise typer.Exit(code=1)

    for name, path in installed:
        typer.echo(f"Installed MCP server for '{name}' -> {path}")


@app.command()
def setup(
    project_root: Path = typer.Option(Path.cwd(), help="Target project directory."),
    budget: int = typer.Option(100_000, help="Default session token budget."),
    client: str = typer.Option("auto", help="MCP client target: auto, all, antigravity, cursor, claude-code, claude-desktop."),
) -> None:
    """One-step setup: initialize .guardian state and register MCP server."""
    resolved = project_root.resolve()
    config = GuardianConfig(project_root=resolved, session_budget_tokens=budget)
    config.checkpoints_dir.mkdir(parents=True, exist_ok=True)
    CheckpointStore(config.db_path)
    typer.echo(f"Initialized AI Task Guardian at {config.state_dir}")

    try:
        installed = install_mcp_for_clients(resolved, client=client)
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        typer.echo(f"MCP setup skipped: {exc}")
        return

    if not installed:
        typer.echo("No existing MCP client directories detected; run 'guardian install-mcp --client <name>' when needed.")
        return

    for name, path in installed:
        typer.echo(f"Registered MCP server for '{name}' -> {path}")


if __name__ == "__main__":
    app()
