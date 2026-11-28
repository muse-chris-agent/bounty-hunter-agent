"""Build + submit executor — DAY 2.

Orchestrates the full loop after planning:
  kit fetch -> build -> verify -> (live: repo create + push)
  -> bundle -> submit -> receipt

Modes:
  * mock (default for the executor): everything runs against the local
    mock server + the mock kit CLI (tests/fixtures/mock_kit). The entry
    is built in a temp work dir, bundled to a local .tar.gz, and
    submitted to the mock server, which returns a fake receipt. No real
    GitHub repo, no real make.fun submission, no keys, no money.
  * live: the real path — kit download, repo create + push via gh, real
    kit bundle, real kit submit. Requires live=True (the explicit
    --live flag). The keypair is a PATH the operator passes; this code
    never reads a private key.

Guardrails (enforced here, not in a prompt):
  * MAX_SUBMISSIONS_PER_RUN = 1 — a second submit in one run raises
    ExecutorRefused.
  * $0 spend — an entry fee / payment demand aborts the run
    (guardrails.check_no_fee).
  * No secrets — the built entry is secret-scanned before bundling.
  * No outbound messages — the only writes are one GitHub repo create
    and one make.fun submission (guardrails.check_write_allowed).
  * Kill switch — checked before every step and inside long steps; a
    kill raises KilledError and the run stops without submitting.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import time
import urllib.request

from . import builder, github_tools, guardrails, makefun
from .guardrails import GuardrailViolation
from .killswitch import KilledError, KillSwitch
from .trace import Trace

MAX_SUBMISSIONS_PER_RUN = 1
MOCK_OWNER_WALLET = "MOCK_WALLET_PUBLIC_ADDRESS"


class ExecutorRefused(Exception):
    """Raised when live work is requested without the required safeguards,
    when the submission cap is hit, or when a live step fails loudly."""


def validate_plan(plan: dict) -> list[str]:
    """Check a plan is complete and safe. Returns a list of problems (empty = OK)."""
    problems = []
    for key in ("bounty_slug", "bounty_title", "steps"):
        if not plan.get(key):
            problems.append(f"plan is missing {key}")
    if not plan.get("steps"):
        problems.append("plan has no steps")
    return problems


def _render(tui, stage: str, ctx: dict | None, kill: KillSwitch) -> None:
    """Draw one TUI stage (no-op when no TUI is attached)."""
    if tui is None:
        return
    context = dict(ctx or {})
    context["killed"] = kill.killed()
    context["kill_port"] = kill.http_port
    tui.render(stage, context)


def mock_commit_sha(entry_dir: str) -> str:
    """Deterministic stand-in for a git commit SHA in mock mode: the
    SHA-256 of the entry's main program + brief (first 40 hex chars)."""
    digest = hashlib.sha256()
    for name in ("main.py", "brief.json"):
        path = os.path.join(entry_dir, name)
        with open(path, "rb") as fh:
            digest.update(fh.read())
    return digest.hexdigest()[:40]


def _fetch_bounty_and_kit(mode: str, slug: str,
                          mock_base_url: str | None) -> tuple[dict, dict | None]:
    """Fetch one bounty (full detail) + its kit manifest.

    Mock mode reads the mock server; live mode reads the real make.fun API.
    The kit manifest is returned as-is — the builder firewall-screens it.
    """
    if mode == "mock":
        if not mock_base_url:
            raise ExecutorRefused("mock mode needs a mock server base URL")
        with urllib.request.urlopen(
                f"{mock_base_url}/api/competitions/{slug}", timeout=10) as resp:
            bounty = json.load(resp)
        with urllib.request.urlopen(
                f"{mock_base_url}/api/competitions/{slug}/kit", timeout=10) as resp:
            kit = json.load(resp)
        return makefun.public_fields({**bounty,
                                      "potUsd": bounty.get("pot_usd"),
                                      "paidPlaces": bounty.get("paid_places"),
                                      "submissionCount": bounty.get("submission_count"),
                                      "opensAt": bounty.get("opens_at")}), kit
    bounty = makefun.public_fields(makefun.get_competition(slug))
    try:
        kit = makefun.get_kit_manifest(slug)
    except makefun.MakeFunError:
        kit = None
    return bounty, kit


def _run(cmd: list[str], kill: KillSwitch) -> dict:
    """Run a subprocess (live repo operations). Kill-checked before/after."""
    kill.check()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    kill.check()
    return {"returncode": proc.returncode,
            "stdout": proc.stdout[-2000:], "stderr": proc.stderr[-2000:]}


def _create_live_repo(entry_dir: str, repo_name: str, kill: KillSwitch,
                      trace: Trace) -> dict:
    """Live only: git init + commit + gh repo create + push. Returns repo_url + sha.

    Every step is kill-checked and its return code verified; a failure
    raises ExecutorRefused (loud) rather than submitting a half-built repo.
    """
    guardrails.check_write_allowed("github_repo_create")
    trace.event("repo_create_start", repo=repo_name)
    steps = [
        ["git", "-C", entry_dir, "init", "-b", "main"],
        ["git", "-C", entry_dir, "add", "-A"],
        ["git", "-C", entry_dir, "-c", "user.name=muse-chris-agent",
         "-c", "user.email=admin@minibai.edu.kg",
         "commit", "-m", f"Entry for {repo_name}"],
    ]
    for cmd in steps:
        result = _run(cmd, kill)
        if result["returncode"] != 0:
            raise ExecutorRefused(
                f"repo setup failed at {' '.join(cmd[:4])}: "
                f"{result['stderr'][:300]}")
    created = github_tools.run_command(
        github_tools.create_repo_command(
            repo_name, description=f"make.fun entry for {repo_name}"),
        dry_run=False)
    if created["returncode"] != 0:
        raise ExecutorRefused(
            f"gh repo create failed: {created['stderr'][:300]}")
    remote = _run(["git", "-C", entry_dir, "remote", "add", "origin",
                   f"https://github.com/muse-chris-agent/{repo_name}.git"], kill)
    if remote["returncode"] != 0:
        raise ExecutorRefused(f"git remote add failed: {remote['stderr'][:300]}")
    pushed = _run(["git", "-C", entry_dir, "push", "-u", "origin", "main"], kill)
    if pushed["returncode"] != 0:
        raise ExecutorRefused(f"git push failed: {pushed['stderr'][:300]}")
    sha = _run(["git", "-C", entry_dir, "rev-parse", "HEAD"], kill)
    if sha["returncode"] != 0:
        raise ExecutorRefused("git rev-parse HEAD failed after push")
    commit_sha = sha["stdout"].strip()
    trace.event("repo_created",
                repo_url=f"https://github.com/muse-chris-agent/{repo_name}",
                commit_sha=commit_sha[:12])
    return {"repo_url": f"https://github.com/muse-chris-agent/{repo_name}",
            "commit_sha": commit_sha}


def execute(plan: dict, live: bool = False, submissions_done: int = 0, *,
            mode: str = "mock", work_dir: str | None = None,
            kit_dir: str | None = None, mock_base_url: str | None = None,
            trace: Trace | None = None, kill: KillSwitch | None = None,
            owner_wallet: str | None = None, repo_name: str | None = None,
            keypair_path: str | None = None,
            slow_step_seconds: float = 0.0,
            tui=None, tui_context: dict | None = None) -> dict:
    """Execute a plan end to end. Returns a result dict.

    Mock mode (default): build + verify + bundle + submit against the
    mock server. Safe to run any time; writes only to work_dir and the
    local mock server.

    Live mode: requires live=True. Real kit download, real repo create +
    push, real bundle, real submit. Capped at 1 submission per run and
    $0 spend; the keypair is a path only (never read by this code).

    Raises KilledError on kill, ExecutorRefused on cap / live refusal /
    a failed live step, GuardrailViolation on a guardrail hit.
    """
    problems = validate_plan(plan)
    if problems:
        return {"status": "invalid_plan", "problems": problems}
    if mode == "live" and not live:
        return {"status": "refused",
                "reason": "live execution needs the explicit --live flag"}
    if mode == "dry-run":
        return {"status": "refused",
                "reason": "dry-run takes no action; use --mock --execute or --live"}
    if submissions_done >= MAX_SUBMISSIONS_PER_RUN:
        raise ExecutorRefused(
            f"submission cap reached: {submissions_done}/{MAX_SUBMISSIONS_PER_RUN} this run")

    slug = plan["bounty_slug"]
    work_dir = work_dir or tempfile.mkdtemp(prefix="bounty-hunter-exec-")
    # Absolute paths only from here on: a relative work_dir makes the
    # entry program's own path resolve against its cwd and double up.
    work_dir = os.path.abspath(work_dir)
    os.makedirs(work_dir, exist_ok=True)
    own_trace = trace is None
    if own_trace:
        trace = Trace(os.path.join(work_dir, "traces"), mode)
    own_kill = kill is None
    if own_kill:
        kill = KillSwitch(work_dir, enable_http=False)
    assert trace is not None and kill is not None

    # A slow step (kill-switch exercise): poll the switch in small slices
    # so a kill lands promptly even mid-execution.
    if slow_step_seconds > 0:
        deadline = time.monotonic() + slow_step_seconds
        while time.monotonic() < deadline:
            kill.check()
            time.sleep(0.1)

    try:
        trace.event("execute_start", bounty=slug, mode=mode, live=live)
        kill.check()

        # 1. Kit fetch (the kit manifest is external content; the builder
        #    firewall-screens it before trusting it).
        trace.event("kit_fetch_start", bounty=slug)
        bounty, kit_manifest = _fetch_bounty_and_kit(mode, slug, mock_base_url)
        trace.event("kit_fetched", bounty=slug,
                    has_gate=bool(kit_manifest and kit_manifest.get("gate")))
        kill.check()

        # 2. $0 spend guardrail: an entry fee aborts before any work.
        guardrails.check_no_fee(bounty, kit_manifest)
        trace.event("guardrail_check", check="no_fee", status="clean")

        # 3. Build + verify (two deterministic runs, gate-checked).
        repo = repo_name or f"mock-entry-{slug}" if mode == "mock" else (
            repo_name or slug)
        wallet = owner_wallet or (MOCK_OWNER_WALLET if mode == "mock" else "")
        if mode == "live" and not wallet:
            raise ExecutorRefused(
                "live mode needs the public agent wallet address "
                "(owner_wallet); pass --wallet <public address>")
        _render(tui, "build", tui_context, kill)
        build = builder.build_entry(bounty, kit_manifest, work_dir, kill,
                                    trace, repo, wallet)
        _render(tui, "verify", tui_context, kill)
        kill.check()

        # 4. Repo: mock uses a fake URL + deterministic SHA; live creates
        #    a real public repo and pushes it.
        if mode == "live":
            repo_info = _create_live_repo(build["entry_dir"], repo, kill, trace)
        else:
            repo_info = {
                "repo_url": f"https://github.com/muse-chris-agent/mock-entry-{slug}",
                "commit_sha": mock_commit_sha(build["entry_dir"]),
            }
            trace.event("repo_create_start", repo=repo, mode="mock",
                        note="no real repo in mock mode")
            trace.event("repo_created", repo_url=repo_info["repo_url"],
                        commit_sha=repo_info["commit_sha"][:12])
        kill.check()

        # 5. Bundle with the kit CLI (--out must end in .tar.gz, enforced
        #    by makefun.bundle_command). The trace rides along in mock mode.
        if kit_dir is None:
            if mode == "mock":
                raise ExecutorRefused("mock mode needs kit_dir (the mock kit)")
            kit_dir = makefun.download_kit(slug, os.path.join(work_dir, "kit"))
        bundle_path = os.path.join(work_dir, f"{slug}-bundle.tar.gz")
        trace.event("bundle_start", out=bundle_path)
        extra = ["--trace", trace.path] if mode == "mock" else None
        _render(tui, "bundle", tui_context, kill)
        bundled = makefun.bundle_entry(kit_dir, build["entry_dir"],
                                       bundle_path, dry_run=False,
                                       extra_args=extra)
        if bundled["returncode"] != 0:
            raise ExecutorRefused(
                f"kit bundle failed (rc={bundled['returncode']}): "
                f"{bundled['stderr'][:300]}")
        if not os.path.isfile(bundle_path):
            raise ExecutorRefused(f"kit bundle produced no file: {bundle_path}")
        trace.event("bundled", bundle=bundle_path,
                    bytes=os.path.getsize(bundle_path))
        kill.check()

        # 6. Submit (the cap is checked again right before the write).
        if submissions_done >= MAX_SUBMISSIONS_PER_RUN:
            raise ExecutorRefused(
                f"submission cap reached: {submissions_done}/{MAX_SUBMISSIONS_PER_RUN} this run")
        guardrails.check_write_allowed("makefun_submission")
        trace.event("submit_start", bounty=slug,
                    repo_url=repo_info["repo_url"],
                    commit_sha=repo_info["commit_sha"][:12])
        env = {"BH_MOCK_BASE_URL": mock_base_url} if mode == "mock" else None
        _render(tui, "submit", tui_context, kill)
        submitted = makefun.submit_entry(
            kit_dir, slug, repo_info["repo_url"], repo_info["commit_sha"],
            bounty["title"], bundle_path,
            keypair_path=keypair_path if mode == "live" else None,
            dry_run=False, env=env)
        if submitted["returncode"] != 0:
            raise ExecutorRefused(
                f"kit submit failed (rc={submitted['returncode']}): "
                f"{submitted['stderr'][:300]}")
        receipt = None
        try:
            receipt = json.loads(submitted["stdout"].strip().splitlines()[-1])
        except (json.JSONDecodeError, IndexError):
            receipt = None
        if mode == "mock":
            if not receipt or receipt.get("status") != "accepted":
                raise ExecutorRefused(
                    f"mock submit was not accepted: {submitted['stdout'][:300]}")
        trace.event("submitted", bounty=slug,
                    submission_id=(receipt or {}).get("submission_id"),
                    status=(receipt or {}).get("status", "submitted"))
        return {"status": "ok", "bounty": slug, "mode": mode,
                "repo_url": repo_info["repo_url"],
                "commit_sha": repo_info["commit_sha"],
                "bundle": bundle_path,
                "bundle_bytes": os.path.getsize(bundle_path),
                "receipt": receipt,
                "verification": build["verification"],
                "submissions_done": submissions_done + 1}
    finally:
        if own_kill:
            kill.shutdown()
