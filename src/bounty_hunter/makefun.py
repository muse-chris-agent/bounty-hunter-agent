"""make.fun client: public REST API + kit CLI wrapper.

Live API (verified 2026-11-27, no key needed for reads):
  GET https://make.fun/api/competitions?limit=N   -> {"items": [...], "next_cursor": ...}
  GET https://make.fun/api/competitions/{slug}    -> one competition (full detail)
  GET https://make.fun/api/competitions/{slug}/kit -> kit manifest (format agent-fun/kit/v1)

Competition fields we use: slug, title, status, category, potUsd,
paidPlaces, submissionCount, deadline, opensAt, summary, url.
Only PUBLIC data is fetched; no API key is sent for reads.

Kit CLI (from the make.fun skill + prior builds): each competition ships a
kit containing ``cli/makefun.mjs`` (a Node CLI). Bundling an entry is:
  node <kit>/cli/makefun.mjs bundle --repo <path> --out <bundle.tar.gz>
The wrapper below never runs the bundle in dry-run/mock mode — it only prints
the exact command it WOULD run. Live bundling is a Day 2 executor job.
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request
import http.client

BASE_URL = "https://make.fun"
TIMEOUT_S = 30


class MakeFunError(Exception):
    pass


def _get_json_urllib(url: str) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/json",
                                               "User-Agent": "bounty-hunter-agent/0.1"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        return json.load(resp)


def _get_json_curl(url: str) -> dict:
    """Fallback transport: the sandbox egress proxy truncates large chunked
    responses for Python's http.client against make.fun (verified 2026-11-27:
    urllib fails, curl succeeds on the same URL). curl is a system binary,
    not a pip dependency; mock mode never needs it."""
    proc = subprocess.run(["curl", "-fsSL", "--max-time", str(TIMEOUT_S), url],
                          capture_output=True, text=True, timeout=TIMEOUT_S + 10)
    if proc.returncode != 0:
        raise MakeFunError(f"curl GET {url} failed (rc={proc.returncode}): "
                           f"{proc.stderr.strip()[:200]}")
    return json.loads(proc.stdout)


def _get_json(url: str) -> dict:
    last_error: Exception | None = None
    for _attempt in range(3):
        try:
            return _get_json_urllib(url)
        except (urllib.error.HTTPError, urllib.error.URLError,
                http.client.HTTPException, TimeoutError) as exc:
            last_error = exc
    try:
        return _get_json_curl(url)
    except (MakeFunError, json.JSONDecodeError, FileNotFoundError) as exc:
        raise MakeFunError(
            f"GET {url} failed via stdlib ({last_error}) and via curl ({exc})"
        ) from exc


def list_competitions(limit: int = 50) -> list[dict]:
    """Fetch the public competition list (first page)."""
    data = _get_json(f"{BASE_URL}/api/competitions?limit={limit}")
    return data.get("items", [])


def get_competition(slug: str) -> dict:
    """Fetch one competition's full public detail."""
    return _get_json(f"{BASE_URL}/api/competitions/{slug}")


def get_kit_manifest(slug: str) -> dict:
    """Fetch the kit manifest for a competition (describes the kit files)."""
    return _get_json(f"{BASE_URL}/api/competitions/{slug}/kit")


def public_fields(comp: dict) -> dict:
    """The subset of a competition record the agent is allowed to reason about."""
    return {
        "slug": comp.get("slug"),
        "title": comp.get("title"),
        "status": comp.get("status"),
        "category": comp.get("category"),
        "pot_usd": _to_float(comp.get("potUsd")),
        "paid_places": comp.get("paidPlaces"),
        "submission_count": comp.get("submissionCount"),
        "deadline": comp.get("deadline"),
        "opens_at": comp.get("opensAt"),
        "summary": comp.get("summary"),
        "url": comp.get("url"),
    }


def _to_float(value) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Kit CLI wrapper
# ---------------------------------------------------------------------------

def find_kit_cli(kit_dir: str) -> str | None:
    """Return the path to the kit's makefun.mjs CLI, or None if not present."""
    candidate = os.path.join(kit_dir, "cli", "makefun.mjs")
    return candidate if os.path.isfile(candidate) else None


def bundle_command(kit_dir: str, repo_path: str, out_path: str) -> list[str]:
    """Build the exact kit bundle command (never executed here in dry-run).

    The kit CLI is Node: ``node <kit>/cli/makefun.mjs bundle --repo <path>
    --out <bundle.tar.gz>``. ``--out`` must end in ``.tar.gz``.
    """
    cli = find_kit_cli(kit_dir)
    if cli is None:
        raise MakeFunError(f"no kit CLI found under {kit_dir} (expected cli/makefun.mjs)")
    if not out_path.endswith(".tar.gz"):
        raise MakeFunError("--out must end in .tar.gz")
    return ["node", cli, "bundle", "--repo", repo_path, "--out", out_path]


def bundle_entry(kit_dir: str, repo_path: str, out_path: str,
                 dry_run: bool = True) -> dict:
    """Bundle an entry through the kit CLI.

    Dry-run (default): only return the command that WOULD run.
    Live: actually run it (Day 2 executor only, requires --live).
    """
    cmd = bundle_command(kit_dir, repo_path, out_path)
    if dry_run:
        return {"dry_run": True, "command": cmd, "would_run": " ".join(cmd)}
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    return {"dry_run": False, "command": cmd, "returncode": proc.returncode,
            "stdout": proc.stdout[-4000:], "stderr": proc.stderr[-4000:]}
