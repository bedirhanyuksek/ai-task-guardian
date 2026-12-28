"""Subprocess-based verification runner for pytest and custom build/lint commands."""

import re
import shlex
import subprocess
from pathlib import Path
from typing import Literal

from task_guardian.core.models import VerificationResult

_PASSED_RE = re.compile(r"(\d+)\s+passed")
_FAILED_RE = re.compile(r"(\d+)\s+failed")
_ERRORS_RE = re.compile(r"(\d+)\s+error")
_SKIPPED_RE = re.compile(r"(\d+)\s+skipped")


class VerificationRunner:
    """Runs real test/build/lint commands and produces honest VerificationResult objects."""

    def __init__(self, project_root: Path) -> None:
        self.project_root = project_root

    def _exec(self, cmd: list[str], timeout_sec: int) -> tuple[int, str, bool]:
        """Run a subprocess command safely, returning (returncode, output, timed_out)."""
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(self.project_root),
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                check=False,
            )
            combined = f"{proc.stdout}\n{proc.stderr}".strip()
            return proc.returncode, combined, False
        except subprocess.TimeoutExpired as exc:
            out = f"{exc.stdout or ''}\n{exc.stderr or ''}".strip()
            return 124, out, True
        except OSError as exc:
            return 127, str(exc), False

    def run_pytest(self, args: list[str] | None = None, timeout_sec: int = 120) -> VerificationResult:
        """Execute pytest in project_root and parse test counts."""
        cmd = ["python3", "-m", "pytest", *(args or [])]
        returncode, combined, timed_out = self._exec(cmd, timeout_sec)
        if timed_out:
            return VerificationResult(
                tests_failed=1,
                build_status="failed",
                summary=f"pytest timed out after {timeout_sec}s",
                command_outputs=[combined[-2000:]] if combined else [],
            )

        passed = self._extract_count(_PASSED_RE, combined)
        failed = self._extract_count(_FAILED_RE, combined) + self._extract_count(_ERRORS_RE, combined)
        skipped = self._extract_count(_SKIPPED_RE, combined)

        if returncode != 0 and failed == 0:
            # Non-zero exit (e.g. collection error or missing pytest) must not look like a pass.
            failed = 1

        build_status: Literal["passed", "failed"] = "passed" if returncode == 0 else "failed"
        return VerificationResult(
            tests_passed=passed,
            tests_failed=failed,
            tests_skipped=skipped,
            build_status=build_status,
            summary=f"pytest exited with code {returncode} ({passed} passed, {failed} failed)",
            command_outputs=[combined[-2000:]] if combined else [],
        )

    def run_command(
        self,
        cmd: list[str] | str,
        *,
        kind: Literal["build", "lint"] = "build",
        timeout_sec: int = 120,
    ) -> VerificationResult:
        """Execute a custom build or lint command without invoking a shell."""
        argv = shlex.split(cmd) if isinstance(cmd, str) else list(cmd)
        if not argv:
            raise ValueError("Verification command must not be empty.")

        returncode, combined, timed_out = self._exec(argv, timeout_sec)
        status: Literal["passed", "failed"] = "passed" if returncode == 0 and not timed_out else "failed"
        summary = (
            f"{kind} command timed out after {timeout_sec}s"
            if timed_out
            else f"{kind} command exited with code {returncode}"
        )
        return VerificationResult(
            build_status=status if kind == "build" else "not_run",
            lint_status=status if kind == "lint" else "not_run",
            summary=summary,
            command_outputs=[combined[-2000:]] if combined else [],
        )

    def run_suite(
        self,
        *,
        run_pytest: bool = True,
        pytest_args: list[str] | None = None,
        build_cmd: list[str] | str | None = None,
        lint_cmd: list[str] | str | None = None,
        timeout_sec: int = 120,
    ) -> VerificationResult:
        """Run any combination of pytest, build, and lint checks and aggregate results."""
        passed = 0
        failed = 0
        skipped = 0
        build_status: Literal["passed", "failed", "not_run"] = "not_run"
        lint_status: Literal["passed", "failed", "not_run"] = "not_run"
        summaries: list[str] = []
        outputs: list[str] = []

        if run_pytest:
            pt = self.run_pytest(args=pytest_args, timeout_sec=timeout_sec)
            passed += pt.tests_passed
            failed += pt.tests_failed
            skipped += pt.tests_skipped
            build_status = pt.build_status
            summaries.append(pt.summary)
            outputs.extend(pt.command_outputs)

        if build_cmd is not None:
            bld = self.run_command(build_cmd, kind="build", timeout_sec=timeout_sec)
            build_status = "failed" if build_status == "failed" else bld.build_status
            summaries.append(bld.summary)
            outputs.extend(bld.command_outputs)

        if lint_cmd is not None:
            lnt = self.run_command(lint_cmd, kind="lint", timeout_sec=timeout_sec)
            lint_status = lnt.lint_status
            summaries.append(lnt.summary)
            outputs.extend(lnt.command_outputs)

        return VerificationResult(
            tests_passed=passed,
            tests_failed=failed,
            tests_skipped=skipped,
            build_status=build_status,
            lint_status=lint_status,
            summary="; ".join(summaries),
            command_outputs=outputs,
        )

    @staticmethod
    def _extract_count(pattern: re.Pattern[str], text: str) -> int:
        match = pattern.search(text)
        return int(match.group(1)) if match else 0
