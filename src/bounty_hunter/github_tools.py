"""GitHub tooling via the `gh` CLI — live mode only.

In mock/dry-run mode these functions only return the command that WOULD run.
Live mode (Day 2 executor, requires --live) actually creates the repo and
pushes. Nothing here ever prints or stores a token: `gh` reads its own
credential store (``~/.config/gh/hosts.yml``).
"""

from __future__ import annotations

import subprocess

AGENT = "muse-chris-agent"


def create_repo_command(name: str, description: str = "") -> list[str]:
    cmd = ["gh", "repo", "create", f"{AGENT}/{name}", "--public"]
    if description:
        cmd += ["--description", description]
    return cmd


def push_command(repo_dir: str, branch: str = "main") -> list[str]:
    return ["git", "-C", repo_dir, "push", "-u", "origin", branch]


def run_command(cmd: list[str], dry_run: bool = True) -> dict:
    """Run a command, or in dry-run just report what WOULD run."""
    if dry_run:
        return {"dry_run": True, "command": cmd, "would_run": " ".join(cmd)}
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    return {"dry_run": False, "command": cmd, "returncode": proc.returncode,
            "stdout": proc.stdout[-4000:], "stderr": proc.stderr[-4000:]}
