# AI Task Guardian — Architecture Overview

## Core Pipeline

1. **ResourceTracker & ResourceEstimator (`resource_manager/`)**
   - Tracks `input_tokens`, `output_tokens`, `cached_tokens`, `context_used_tokens`, and provider rate-limit headers.
   - Computes dynamic `shutdown_reserve_tokens` based on modified file count and pending verifications.
   - Evaluates whether a candidate `TaskStep` fits inside `effective_remaining_tokens = remaining_tokens - shutdown_reserve_tokens`.

2. **PolicyEngine (`engine/policy.py`)**
   - Evaluates four signals: budget runway ratio, context window pressure, rate-limit headroom, and consecutive failures.
   - Applies hysteresis between `NORMAL` and `RESOURCE_OPTIMIZATION` and monotonic narrowing once `COMPLETION_PRIORITY` or `SAFE_SHUTDOWN` is entered.

3. **TaskPlanner (`task_planner/planner.py`)**
   - Manages step dependencies and enforces `COMPLETION_PRIORITY` (blocks starting new `PENDING` steps; only finishes `IN_PROGRESS` steps).
   - Enforces `VerificationFailedError` if `mark_completed` is called without passing verification.

4. **CheckpointManager & RecoveryLoader (`checkpoint/`, `recovery/`)**
   - Saves checkpoints atomically with SHA-256 checksums, SQLite WAL index, and Git diff patches.
   - Recovers gracefully by falling back to earlier verified checkpoints if the newest file is corrupted.

5. **ProviderAdapter (`providers/`)**
   - `MockProvider` for deterministic tests and offline demos.
   - `AnthropicProvider` and `OpenAIProvider` for official API usage and rate-limit header extraction.
