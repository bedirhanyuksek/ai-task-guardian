"""Automatic MCP client configuration installer for AI Task Guardian."""

from __future__ import annotations

import json
import platform
import sys
from pathlib import Path
from typing import Any

from task_guardian.checkpoint.manager import atomic_write_text


def default_client_config_paths(home: Path | None = None) -> dict[str, Path]:
    """Return standard MCP configuration file paths per supported client."""
    base = home or Path.home()
    system = platform.system().lower()
    if system == "darwin":
        claude_desktop = base / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    elif system == "windows":
        claude_desktop = base / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json"
    else:
        claude_desktop = base / ".config" / "Claude" / "claude_desktop_config.json"

    return {
        "antigravity": base / ".gemini" / "antigravity" / "mcp_config.json",
        "cursor": base / ".cursor" / "mcp.json",
        "claude-code": base / ".claude.json",
        "claude-desktop": claude_desktop,
    }


def build_mcp_server_entry(
    project_root: Path,
    *,
    python_executable: str | None = None,
) -> dict[str, Any]:
    """Build the mcpServers['ai-task-guardian'] entry for the local repo."""
    src_path = (project_root.resolve() / "src").as_posix()
    return {
        "command": python_executable or sys.executable,
        "args": ["-m", "task_guardian.mcp.server"],
        "env": {"PYTHONPATH": src_path},
    }


def install_mcp_to_file(
    config_path: Path,
    project_root: Path,
    *,
    python_executable: str | None = None,
) -> Path:
    """Safely merge ai-task-guardian into an existing or new MCP JSON config file."""
    data: dict[str, Any] = {}
    if config_path.exists():
        raw = config_path.read_text(encoding="utf-8").strip()
        if raw:
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise ValueError(f"Expected JSON object in {config_path}")
            data = parsed

    servers = data.get("mcpServers")
    if servers is None:
        servers = {}
    elif not isinstance(servers, dict):
        raise ValueError(f"'mcpServers' in {config_path} must be a JSON object")

    servers["ai-task-guardian"] = build_mcp_server_entry(
        project_root, python_executable=python_executable
    )
    data["mcpServers"] = servers
    atomic_write_text(config_path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return config_path


def install_mcp_for_clients(
    project_root: Path,
    *,
    client: str = "auto",
    config_path: Path | None = None,
    home: Path | None = None,
) -> list[tuple[str, Path]]:
    """Install MCP config for a specific path, named client, or auto-detected clients."""
    if config_path is not None:
        written = install_mcp_to_file(config_path.resolve(), project_root)
        return [("custom", written)]

    base_home = home or Path.home()
    candidates = default_client_config_paths(home=base_home)
    normalized = client.strip().lower()

    if normalized == "auto":
        targets = [
            (name, path)
            for name, path in candidates.items()
            if path.exists() or (path.parent != base_home and path.parent.exists())
        ]
    elif normalized == "all":
        targets = list(candidates.items())
    elif normalized in candidates:
        targets = [(normalized, candidates[normalized])]
    else:
        supported = ", ".join(["auto", "all", *candidates.keys()])
        raise ValueError(f"Unknown client '{client}'. Supported: {supported}")

    installed: list[tuple[str, Path]] = []
    for name, path in targets:
        installed.append((name, install_mcp_to_file(path, project_root)))
    return installed
