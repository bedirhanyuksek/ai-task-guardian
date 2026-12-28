"""Git repository state and diff capture for verifiable checkpoints."""

import hashlib
import subprocess
from pathlib import Path

from task_guardian.core.models import GitSnapshot


def _run_git(repo_root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def capture_git_snapshot(repo_root: Path, diff_output_dir: Path | None = None, tag: str = "ckpt") -> GitSnapshot | None:
    """Capture branch, commit, dirty files, and diff patch if repo_root is a Git repo."""
    check = _run_git(repo_root, "rev-parse", "--is-inside-work-tree")
    if check.returncode != 0 or check.stdout.strip() != "true":
        return None

    branch_res = _run_git(repo_root, "rev-parse", "--abbrev-ref", "HEAD")
    branch = branch_res.stdout.strip() if branch_res.returncode == 0 else "HEAD"

    commit_res = _run_git(repo_root, "rev-parse", "HEAD")
    head_commit = commit_res.stdout.strip() if commit_res.returncode == 0 else None

    status_res = _run_git(repo_root, "status", "--porcelain")
    staged: list[str] = []
    modified: list[str] = []
    untracked: list[str] = []

    for line in status_res.stdout.splitlines():
        if len(line) < 4:
            continue
        x, y, filepath = line[0], line[1], line[3:]
        if x == "?" and y == "?":
            untracked.append(filepath)
        else:
            if x not in (" ", "?"):
                staged.append(filepath)
            if y not in (" ", "?"):
                modified.append(filepath)

    diff_stat_res = _run_git(repo_root, "diff", "--stat")
    diff_stat = diff_stat_res.stdout.strip() if diff_stat_res.returncode == 0 else ""

    diff_file_path: str | None = None
    diff_sha256: str | None = None
    diff_res = _run_git(repo_root, "diff", "HEAD") if head_commit else _run_git(repo_root, "diff")
    diff_text = diff_res.stdout if diff_res.returncode == 0 else ""

    if diff_text and diff_output_dir is not None:
        diff_output_dir.mkdir(parents=True, exist_ok=True)
        patch_path = diff_output_dir / f"{tag}.patch"
        tmp_path = diff_output_dir / f".{tag}.patch.tmp"
        tmp_path.write_text(diff_text, encoding="utf-8")
        tmp_path.replace(patch_path)
        diff_file_path = str(patch_path)
        diff_sha256 = hashlib.sha256(diff_text.encode("utf-8")).hexdigest()

    return GitSnapshot(
        repo_root=str(repo_root),
        branch=branch,
        head_commit=head_commit,
        is_dirty=bool(staged or modified or untracked),
        staged_files=staged,
        modified_files=modified,
        untracked_files=untracked,
        diff_stat=diff_stat,
        diff_file_path=diff_file_path,
        diff_sha256=diff_sha256,
    )
