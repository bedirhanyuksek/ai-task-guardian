"""Unit tests for ProviderAdapter implementations and VerificationRunner."""

from pathlib import Path

import pytest

from task_guardian.core.enums import ExecutionMode, ResourceConfidence
from task_guardian.core.exceptions import ProviderError
from task_guardian.core.models import TaskStep
from task_guardian.providers.anthropic import AnthropicProvider
from task_guardian.providers.mock_provider import MockProvider
from task_guardian.providers.openai import OpenAIProvider
from task_guardian.verification.runner import VerificationRunner


def test_mock_provider_compresses_in_optimization_mode() -> None:
    provider = MockProvider(tokens_per_step=2_000, simulated_tpm_limit=10_000)
    step = TaskStep(step_id="s1", title="Analyze")

    normal_resp = provider.execute_step(step, ExecutionMode.NORMAL)
    opt_resp = provider.execute_step(step, ExecutionMode.RESOURCE_OPTIMIZATION)

    assert normal_resp.confidence == ResourceConfidence.EXACT
    assert (opt_resp.input_tokens + opt_resp.output_tokens) < (
        normal_resp.input_tokens + normal_resp.output_tokens
    )
    assert provider.capabilities.supports_account_quota_query is False


def test_real_providers_fail_honestly_without_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    step = TaskStep(step_id="s1", title="Test")

    with pytest.raises(ProviderError, match="ANTHROPIC_API_KEY"):
        AnthropicProvider(api_key=None).execute_step(step, ExecutionMode.NORMAL)

    with pytest.raises(ProviderError, match="OPENAI_API_KEY"):
        OpenAIProvider(api_key=None).execute_step(step, ExecutionMode.NORMAL)


def test_verification_runner_executes_real_pytest(tmp_path: Path) -> None:
    test_file = tmp_path / "test_sample.py"
    test_file.write_text("def test_ok():\n    assert 1 + 1 == 2\n", encoding="utf-8")

    result = VerificationRunner(tmp_path).run_pytest(["test_sample.py"])
    assert result.is_success is True
    assert result.tests_passed == 1
    assert result.tests_failed == 0


def test_verification_runner_build_lint_suite_and_timeout(tmp_path: Path) -> None:
    test_file = tmp_path / "test_ok.py"
    test_file.write_text("def test_pass():\n    assert True\n", encoding="utf-8")

    runner = VerificationRunner(tmp_path)
    ok_suite = runner.run_suite(
        run_pytest=True,
        pytest_args=["test_ok.py"],
        build_cmd="python3 -c 'print(1)'",
        lint_cmd="python3 -c 'print(2)'",
    )
    assert ok_suite.is_success is True
    assert ok_suite.tests_passed == 1
    assert ok_suite.build_status == "passed"
    assert ok_suite.lint_status == "passed"

    fail_lint = runner.run_command("python3 -c 'import sys; sys.exit(1)'", kind="lint")
    assert fail_lint.is_success is False
    assert fail_lint.lint_status == "failed"

    timed_out = runner.run_command("python3 -c 'import time; time.sleep(2)'", kind="build", timeout_sec=1)
    assert timed_out.is_success is False
    assert timed_out.build_status == "failed"
    assert "timed out" in timed_out.summary
