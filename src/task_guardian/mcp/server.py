"""Zero-dependency MCP (Model Context Protocol) stdio server for AI Task Guardian."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

from task_guardian.checkpoint.manager import CheckpointManager
from task_guardian.checkpoint.store import CheckpointStore
from task_guardian.core.config import GuardianConfig
from task_guardian.core.enums import ExecutionMode, ResourceConfidence, TaskStatus
from task_guardian.core.exceptions import GuardianError
from task_guardian.core.models import Checkpoint, ResourceSnapshot, TaskStep, VerificationResult
from task_guardian.engine.adaptive_engine import AdaptiveExecutionEngine
from task_guardian.engine.policy import PolicyEngine
from task_guardian.engine.shutdown import build_shutdown_report
from task_guardian.recovery.loader import RecoveryLoader
from task_guardian.resource_manager.estimator import ResourceEstimator
from task_guardian.resource_manager.tracker import ResourceTracker
from task_guardian.task_planner.planner import TaskPlanner
from task_guardian.cost_history import History
from task_guardian.subscriptions import cached_reading
from task_guardian.verification.runner import VerificationRunner

PROTOCOL_VERSION = "2024-11-05"


def _tool_schema(
    name: str,
    description: str,
    properties: dict[str, Any],
    required: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": required or [],
        },
    }


TOOLS: list[dict[str, Any]] = [
    _tool_schema(
        "guardian_init",
        "Initialize .guardian state directory and SQLite checkpoint store in a project.",
        {
            "project_root": {"type": "string", "description": "Absolute path to project root."},
            "budget": {"type": "integer", "description": "Session token budget.", "default": 100000},
        },
        required=["project_root"],
    ),
    _tool_schema(
        "guardian_status",
        "Get latest valid checkpoint status, execution mode, and completed/pending steps.",
        {
            "project_root": {"type": "string"},
            "session_id": {"type": "string"},
        },
        required=["project_root"],
    ),
    _tool_schema(
        "guardian_evaluate_policy",
        "Evaluate adaptive ExecutionMode and whether a candidate step fits within safe reserve.",
        {
            "project_root": {"type": "string"},
            "current_mode": {
                "type": "string",
                "enum": [m.value for m in ExecutionMode],
                "default": "normal",
            },
            "session_budget_tokens": {"type": "integer"},
            "tokens_used": {"type": "integer", "default": 0},
            "next_step_estimated_tokens": {"type": "integer", "default": 3000},
            "modified_files_count": {"type": "integer", "default": 0},
            "consecutive_failures": {"type": "integer", "default": 0},
        },
        required=["project_root", "session_budget_tokens"],
    ),
    _tool_schema(
        "guardian_save_checkpoint",
        "Save an atomic SHA-256 verified checkpoint with Git snapshot and resume instructions.",
        {
            "project_root": {"type": "string"},
            "session_id": {"type": "string"},
            "task_id": {"type": "string"},
            "task_description": {"type": "string"},
            "execution_mode": {"type": "string", "default": "normal"},
            "execution_state": {"type": "string", "default": "running"},
            "completed_steps": {"type": "array", "items": {"type": "object"}},
            "pending_steps": {"type": "array", "items": {"type": "object"}},
            "modified_files": {"type": "array", "items": {"type": "string"}},
            "technical_decisions": {"type": "array", "items": {"type": "string"}},
            "known_issues": {"type": "array", "items": {"type": "string"}},
            "next_recommended_action": {"type": "string", "default": ""},
            "session_budget_tokens": {"type": "integer", "default": 100000},
            "tokens_used": {"type": "integer", "default": 0},
        },
        required=["project_root", "session_id", "task_id", "task_description"],
    ),
    _tool_schema(
        "guardian_verify",
        "Run pytest and/or custom build and lint verification commands in the project.",
        {
            "project_root": {"type": "string"},
            "run_pytest": {"type": "boolean", "default": True},
            "build_cmd": {"type": "string"},
            "lint_cmd": {"type": "string"},
            "timeout_sec": {"type": "integer", "default": 120},
        },
        required=["project_root"],
    ),
    _tool_schema(
        "guardian_report",
        "Generate an honest Safe Shutdown / completion report from the latest valid checkpoint.",
        {
            "project_root": {"type": "string"},
            "session_id": {"type": "string"},
        },
        required=["project_root"],
    ),
    _tool_schema(
        "guardian_start_session",
        "Start an adaptive session with a step plan and budget so Guardian automatically manages mode transitions.",
        {
            "project_root": {"type": "string"},
            "session_id": {"type": "string"},
            "task_id": {"type": "string"},
            "task_description": {"type": "string"},
            "steps": {
                "type": "array", "items": {"type": "object"},
                "description": "Steps with step_id, title, dependencies and optional flag. "
                               "Set deliverable=true only for a separately usable outcome. "
                               "Supply quota_cost per window in points or cost_group for learned subscription costs.",
            },
            "session_budget_tokens": {
                "type": "integer",
                "description": "Independent token cap. Defaults to 12000 only for legacy plans.",
            },
        },
        required=["project_root", "session_id", "task_id", "task_description", "steps"],
    ),
    _tool_schema(
        "guardian_next_step",
        "Evaluate adaptive policy, transition ExecutionMode if quota is tight, and return the next allowed step or Safe Shutdown report.",
        {
            "project_root": {"type": "string"},
            "session_id": {"type": "string"},
            "session_budget_tokens": {"type": "integer"},
            "agent": {"type": "string", "enum": ["codex", "claude", "antigravity"]},
            "agent_session_id": {"type": "string", "description": "Hook session ID for quota_cost plans. Defaults to session_id."},
        },
        required=["project_root", "session_id"],
    ),
    _tool_schema(
        "guardian_complete_step",
        "Complete the active step. Set verify=true to run pytest for verification-required steps.",
        {
            "project_root": {"type": "string"},
            "session_id": {"type": "string"},
            "step_id": {"type": "string"},
            "tokens_used": {"type": "integer"},
            "files_touched": {"type": "array", "items": {"type": "string"}},
            "decision_note": {"type": "string", "default": ""},
            "verify": {"type": "boolean", "default": False},
        },
        required=["project_root", "session_id", "step_id"],
    ),
]


class GuardianMCPServer:
    """Handles MCP JSON-RPC 2.0 requests for AI Task Guardian."""

    def __init__(self) -> None:
        self._sessions: dict[tuple[str, str], AdaptiveExecutionEngine] = {}
        self._observing = {}
        self._handlers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
            "guardian_init": self._handle_init,
            "guardian_status": self._handle_status,
            "guardian_evaluate_policy": self._handle_evaluate_policy,
            "guardian_save_checkpoint": self._handle_save_checkpoint,
            "guardian_verify": self._handle_verify,
            "guardian_report": self._handle_report,
            "guardian_start_session": self._handle_start_session,
            "guardian_next_step": self._handle_next_step,
            "guardian_complete_step": self._handle_complete_step,
        }

    def handle_request(self, request: dict[str, Any]) -> dict[str, Any] | None:
        """Process a single JSON-RPC 2.0 request dict; returns None for notifications."""
        method = request.get("method")
        req_id = request.get("id")
        params = request.get("params") or {}

        if method == "notifications/initialized":
            return None
        if method == "ping":
            return self._ok(req_id, {})
        if method == "initialize":
            return self._ok(
                req_id,
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "ai-task-guardian", "version": "0.1.0"},
                },
            )
        if method == "tools/list":
            return self._ok(req_id, {"tools": TOOLS})
        if method == "tools/call":
            tool_name = params.get("name", "")
            args = params.get("arguments") or {}
            handler = self._handlers.get(tool_name)
            if handler is None:
                return self._error(req_id, -32601, f"Unknown tool: {tool_name}")
            try:
                payload = handler(args)
                return self._ok(
                    req_id,
                    {
                        "content": [
                            {"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}
                        ],
                        "isError": False,
                    },
                )
            except (GuardianError, ValueError, KeyError, TypeError) as exc:
                return self._ok(
                    req_id,
                    {
                        "content": [{"type": "text", "text": f"Error: {exc}"}],
                        "isError": True,
                    },
                )

        if req_id is None:
            return None
        return self._error(req_id, -32601, f"Method not found: {method}")

    def _handle_init(self, args: dict[str, Any]) -> dict[str, Any]:
        root = Path(args["project_root"]).resolve()
        budget = int(args.get("budget", 100_000))
        config = GuardianConfig(project_root=root, session_budget_tokens=budget)
        config.checkpoints_dir.mkdir(parents=True, exist_ok=True)
        CheckpointStore(config.db_path)
        return {"initialized": True, "state_dir": str(config.state_dir), "budget": budget}

    def _handle_status(self, args: dict[str, Any]) -> dict[str, Any]:
        root = Path(args["project_root"]).resolve()
        config = GuardianConfig(project_root=root)
        outcome = RecoveryLoader(config).load_latest(session_id=args.get("session_id"))
        ckpt = outcome.checkpoint
        return {
            "checkpoint_id": ckpt.checkpoint_id,
            "session_id": ckpt.session_id,
            "execution_mode": ckpt.execution_mode.value,
            "execution_state": ckpt.execution_state,
            "completed_steps": [s.step_id for s in ckpt.completed_steps],
            "pending_steps": [s.step_id for s in ckpt.pending_steps],
            "remaining_tokens": ckpt.resource_snapshot.remaining_tokens,
            "shutdown_reserve_tokens": ckpt.resource_snapshot.shutdown_reserve_tokens,
            "recovered_from_fallback": outcome.recovered_from_fallback,
        }

    def _handle_evaluate_policy(self, args: dict[str, Any]) -> dict[str, Any]:
        root = Path(args["project_root"]).resolve()
        budget = int(args["session_budget_tokens"])
        used = int(args.get("tokens_used", 0))
        next_cost = int(args.get("next_step_estimated_tokens", 3000))
        config = GuardianConfig(project_root=root, session_budget_tokens=budget)
        estimator = ResourceEstimator(config)
        reserve = estimator.calculate_shutdown_reserve(
            modified_files_count=int(args.get("modified_files_count", 0)),
            verification_pending=True,
        )
        snapshot = ResourceSnapshot(
            input_tokens=used,
            output_tokens=0,
            session_budget_tokens=budget,
            shutdown_reserve_tokens=reserve,
            confidence=ResourceConfidence.ESTIMATED,
            provider_name="mcp",
        )
        decision = PolicyEngine(config).evaluate(
            current_mode=ExecutionMode(args.get("current_mode", "normal")),
            snapshot=snapshot,
            next_step_estimated_cost=next_cost,
            consecutive_failures=int(args.get("consecutive_failures", 0)),
        )
        return {
            "mode": decision.mode.value,
            "allow_execution": decision.allow_execution,
            "reasons": decision.reasons,
            "remaining_tokens": snapshot.remaining_tokens,
            "effective_remaining_tokens": snapshot.effective_remaining_tokens,
            "shutdown_reserve_tokens": reserve,
        }

    def _handle_save_checkpoint(self, args: dict[str, Any]) -> dict[str, Any]:
        root = Path(args["project_root"]).resolve()
        budget = int(args.get("session_budget_tokens", 100_000))
        used = int(args.get("tokens_used", 0))
        session_id = str(args["session_id"])
        config = GuardianConfig(project_root=root, session_budget_tokens=budget)
        manager = CheckpointManager(config)
        seq = len(CheckpointStore(config.db_path).list_checkpoints(session_id=session_id)) + 1
        ckpt_id = f"ckpt_{seq:04d}"

        completed = [
            TaskStep.model_validate({**s, "status": TaskStatus.COMPLETED.value})
            for s in args.get("completed_steps", [])
        ]
        pending = [TaskStep.model_validate(s) for s in args.get("pending_steps", [])]

        ckpt = Checkpoint(
            checkpoint_id=ckpt_id,
            session_id=session_id,
            task_id=str(args["task_id"]),
            task_description=str(args["task_description"]),
            execution_mode=ExecutionMode(args.get("execution_mode", "normal")),
            execution_state=str(args.get("execution_state", "running")),
            completed_steps=completed,
            pending_steps=pending,
            modified_files=list(args.get("modified_files", [])),
            technical_decisions=list(args.get("technical_decisions", [])),
            known_issues=list(args.get("known_issues", [])),
            remaining_work=[f"{s.step_id}: {s.title}" for s in pending],
            next_recommended_action=str(args.get("next_recommended_action", "")),
            resume_instructions=f"guardian resume --session-id {session_id}",
            resource_snapshot=ResourceSnapshot(
                input_tokens=used,
                session_budget_tokens=budget,
                confidence=ResourceConfidence.ESTIMATED,
                provider_name="mcp",
            ),
        )
        sealed = manager.save(ckpt, capture_git=True)
        return {
            "checkpoint_id": sealed.checkpoint_id,
            "checksum_sha256": sealed.checksum_sha256,
            "session_id": sealed.session_id,
        }

    def _handle_verify(self, args: dict[str, Any]) -> dict[str, Any]:
        root = Path(args["project_root"]).resolve()
        runner = VerificationRunner(root)
        res = runner.run_suite(
            run_pytest=bool(args.get("run_pytest", True)),
            build_cmd=args.get("build_cmd"),
            lint_cmd=args.get("lint_cmd"),
            timeout_sec=int(args.get("timeout_sec", 120)),
        )
        return {
            "is_success": res.is_success,
            "tests_passed": res.tests_passed,
            "tests_failed": res.tests_failed,
            "build_status": res.build_status,
            "lint_status": res.lint_status,
            "summary": res.summary,
        }

    def _handle_report(self, args: dict[str, Any]) -> dict[str, Any]:
        root = Path(args["project_root"]).resolve()
        config = GuardianConfig(project_root=root)
        outcome = RecoveryLoader(config).load_latest(session_id=args.get("session_id"))
        rep = build_shutdown_report(outcome.checkpoint)
        return rep.model_dump(mode="json")

    def _get_or_recover_engine(
        self, root: Path, session_id: str, budget_override: int | None = None
    ) -> AdaptiveExecutionEngine:
        key = (str(root), session_id)
        if key in self._sessions:
            return self._sessions[key]
        base_config = GuardianConfig(project_root=root)
        ckpt = RecoveryLoader(base_config).load_latest(session_id=session_id).checkpoint
        budget = budget_override or ckpt.resource_snapshot.session_budget_tokens
        cfg = GuardianConfig(project_root=root, session_budget_tokens=budget)
        mgr = CheckpointManager(cfg)
        engine = AdaptiveExecutionEngine.from_checkpoint(
            ckpt,
            config=cfg,
            checkpoint_callback=lambda c: mgr.save(c, capture_git=True),
            carry_over_usage=(budget_override is None),
        )
        self._sessions[key] = engine
        return engine

    def _handle_start_session(self, args: dict[str, Any]) -> dict[str, Any]:
        root = Path(args["project_root"]).resolve()
        session_id = str(args["session_id"])
        steps = [TaskStep.model_validate(s) for s in args["steps"]]
        if not steps:
            raise ValueError("steps must not be empty")
        if any(step.status != TaskStatus.PENDING for step in steps):
            raise ValueError("New sessions must start with pending steps")
        planner = TaskPlanner(steps)
        if planner.uses_subscription:
            planner.subscription_plan({}, {})
        budget = args.get("session_budget_tokens", None if planner.uses_subscription else 12_000)

        cfg = GuardianConfig(project_root=root, session_budget_tokens=budget)
        mgr = CheckpointManager(cfg)
        engine = AdaptiveExecutionEngine(
            config=cfg,
            session_id=session_id,
            task_id=str(args["task_id"]),
            task_description=str(args["task_description"]),
            planner=planner,
            tracker=ResourceTracker(cfg, provider_name="mcp_session"),
            checkpoint_callback=lambda c: mgr.save(c, capture_git=True),
        )
        ckpt = engine.build_checkpoint(
            execution_state="running",
            next_action=("Call guardian_next_step with agent and agent_session_id" if planner.uses_subscription
                         else f"Start step {steps[0].step_id}: {steps[0].title}"),
        )
        self._observing.pop((str(root), session_id), None)
        self._sessions[(str(root), session_id)] = engine
        return {
            "session_id": session_id,
            "checkpoint_id": ckpt.checkpoint_id,
            "mode": engine.mode.value,
            "total_steps": len(steps),
            "next_step": None if planner.uses_subscription else steps[0].model_dump(mode="json"),
        }

    def _handle_next_step(self, args: dict[str, Any]) -> dict[str, Any]:
        root = Path(args["project_root"]).resolve()
        session_id = str(args["session_id"])
        budget_override = args.get("session_budget_tokens")
        engine = self._get_or_recover_engine(
            root, session_id, int(budget_override) if budget_override is not None else None
        )

        if not engine.planner.pending_steps:
            ckpt = engine.build_checkpoint(
                execution_state="completed",
                next_action="None - all steps completed and verified",
            )
            return {
                "mode": engine.mode.value,
                "allow_execution": False,
                "completed": True,
                "report": build_shutdown_report(ckpt).model_dump(mode="json"),
            }

        plan = None
        candidate = engine.planner.select_next_step(engine.mode)
        if engine.planner.uses_subscription:
            agent = args.get("agent")
            client_session = args.get("agent_session_id", session_id)
            reading = cached_reading(agent, client_session)
            plan = engine.planner.subscription_plan(
                reading.get("values", {}), reading.get("previous", {}), History(root, agent)
            )
            if not plan["selected"]:
                return {
                    "mode": engine.mode.value, "allow_execution": False, "completed": False,
                    "subscription_plan": plan,
                    "reasons": ["No safe next step. Check fresh hook readings, estimates and reserve."],
                }
            if candidate is not None:
                candidate = engine.planner.get_step(plan["selected"][0])
        decision = engine.evaluate_policy(candidate)
        snapshot = engine._current_snapshot()
        fit = (
            engine.estimator.evaluate_step_fit(
                snapshot, candidate, burn_rate_multiplier=engine.tracker.burn_rate_multiplier
            )
            if candidate is not None
            else None
        )

        if not decision.allow_execution or candidate is None or (fit is not None and not fit.allowed):
            if fit is not None and not fit.allowed:
                engine.known_issues.append(fit.reason)
            engine.planner.pause_open_steps()
            engine.mode = ExecutionMode.SAFE_SHUTDOWN
            ckpt = engine.build_checkpoint(
                execution_state="safe_shutdown",
                next_action=(
                    f"Resume at step {candidate.step_id}: {candidate.title}"
                    if candidate
                    else "Review pending steps and resume with additional budget"
                ),
            )
            return {
                "mode": engine.mode.value,
                "allow_execution": False,
                "completed": False,
                "reasons": decision.reasons + ([fit.reason] if fit and not fit.allowed else []),
                "report": build_shutdown_report(ckpt).model_dump(mode="json"),
            }

        if candidate.status != TaskStatus.IN_PROGRESS:
            engine.planner.mark_in_progress(candidate.step_id)
            if plan is not None:
                self._observing[(str(root), session_id)] = (agent, client_session, reading)
        return {
            "mode": engine.mode.value,
            "allow_execution": True,
            "reasons": decision.reasons,
            "step": candidate.model_dump(mode="json"),
            "subscription_plan": plan,
            "remaining_tokens": snapshot.remaining_tokens,
            "effective_remaining_tokens": snapshot.effective_remaining_tokens,
        }

    def _handle_complete_step(self, args: dict[str, Any]) -> dict[str, Any]:
        root = Path(args["project_root"]).resolve()
        session_id = str(args["session_id"])
        step_id = str(args["step_id"])
        engine = self._get_or_recover_engine(root, session_id)
        step = engine.planner.get_step(step_id)

        if step.status != TaskStatus.IN_PROGRESS:
            raise ValueError("Request guardian_next_step before completing this step")
        verify = args.get("verify", False)
        if not isinstance(verify, bool) or (step.verification_required and not verify):
            raise ValueError("This step requires verify=true to run pytest before completion")

        tokens_used = args.get("tokens_used")
        used = int(tokens_used) if tokens_used is not None else step.estimated_tokens
        input_tok = int(used * 0.6)
        output_tok = used - input_tok

        files_touched = list(args.get("files_touched", []))
        if files_touched:
            step.files_touched.extend(f for f in files_touched if f not in step.files_touched)
            engine.modified_files.update(files_touched)

        decision_note = str(args.get("decision_note", ""))
        if decision_note:
            engine.technical_decisions.append(decision_note)

        if verify:
            verification = VerificationRunner(root).run_pytest()
        else:
            verification = VerificationResult(
                build_status="not_run",
                summary="Step completed via MCP",
            )

        engine.last_verification = verification
        engine.tracker.record_usage(
            input_tokens=input_tok,
            output_tokens=output_tok,
            estimated_tokens=step.estimated_tokens,
            confidence=ResourceConfidence.ESTIMATED,
        )
        accepted = verification.is_success or (not verify and not step.verification_required)
        engine.tracker.record_step_outcome(success=accepted)
        if accepted:
            engine.planner.mark_completed(step_id, verification=verification)

        recorded = False
        if accepted:
            opening = self._observing.pop((str(root), session_id), None)
            if opening and verification.is_success:
                agent, client_session, reading = opening
                recorded = History(root, agent).record(
                    step.model_dump(mode="json"), reading, cached_reading(agent, client_session)
                )

        state = "completed" if not engine.planner.pending_steps else "running"
        ckpt = engine.build_checkpoint(
            execution_state=state,
            next_action="Call guardian_next_step" if state == "running" else "All steps completed",
        )
        return {
            "checkpoint_id": ckpt.checkpoint_id,
            "mode": engine.mode.value,
            "completed_steps": len(ckpt.completed_steps),
            "pending_steps": len(ckpt.pending_steps),
            "verification_success": verification.is_success,
            "cost_sample_recorded": recorded,
            "report": build_shutdown_report(ckpt).model_dump(mode="json") if state == "completed" else None,
        }

    @staticmethod
    def _ok(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def run_stdio_server() -> None:
    """Run the MCP server reading line-delimited JSON-RPC 2.0 from stdin."""
    server = GuardianMCPServer()
    for line in sys.stdin:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            request = json.loads(stripped)
        except json.JSONDecodeError as exc:
            err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            sys.stdout.write(json.dumps(err) + "\n")
            sys.stdout.flush()
            continue

        response = server.handle_request(request)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()


def main() -> None:
    """Entrypoint for guardian-mcp."""
    run_stdio_server()


if __name__ == "__main__":
    main()
