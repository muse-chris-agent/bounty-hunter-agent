"""Guardrails enforced in code (SAFETY.md rules 2-5).

These are the checks the executor runs before it is allowed to build,
bundle or submit anything. They are pure functions so they are easy to
test; the executor calls them and aborts the run (never silently skips)
when one fails.

Rules enforced here:
  * $0 spend — an entry fee / payment demand aborts the run.
  * No secrets in the entry — the built files are scanned for key/token
    patterns before bundling (the same patterns as the pre-push grep in
    SAFETY.md). A hit aborts the run.
  * Output validation — the built program's output must pass the bounty
    gate (exists, size/format limits, deterministic across two runs).
  * No outbound messages — the only writes a run may make are one public
    GitHub repo create and one make.fun submission. Anything else (email,
    DM, post) is refused.
"""

from __future__ import annotations

import hashlib
import os
import re

# Patterns that must never appear in a file we are about to bundle/push.
# Mirrors the pre-push grep in SAFETY.md (api keys, private keys, tokens).
SECRET_PATTERNS = [
    re.compile(r"api[_-]?key\s*[:=]\s*['\"][^'\"]{8,}['\"]", re.I),
    re.compile(r"BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY", re.I),
    re.compile(r"private[_-]?key\s*[:=]\s*['\"][^'\"]{8,}['\"]", re.I),
    re.compile(r"ghp_[A-Za-z0-9]{20,}", re.I),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}", re.I),
    re.compile(r"sk-[A-Za-z0-9]{20,}", re.I),
    re.compile(r"mnemonic\s*[:=]", re.I),
    re.compile(r"AKIA[0-9A-Z]{16}", re.I),
]

# Words that indicate a bounty/kit demands payment to enter.
FEE_MARKERS = (
    "entry fee", "entry_fee", "pay to enter", "payment required",
    "deposit required", "stake", "pay $", "pay usd",
)

# The only outbound writes a run is allowed to make.
ALLOWED_WRITES = ("github_repo_create", "makefun_submission")


class GuardrailViolation(Exception):
    """Raised when a guardrail blocks an action. The run aborts, loudly."""


def scan_for_secrets(paths: list[str]) -> list[str]:
    """Scan files for secret-looking content. Returns offending 'path:pattern'.

    A hit is a hard stop: the executor aborts rather than bundling a secret.
    """
    hits = []
    for path in paths:
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        for pattern in SECRET_PATTERNS:
            if pattern.search(text):
                hits.append(f"{path}:{pattern.pattern[:40]}")
    return hits


def check_no_fee(bounty: dict, kit_manifest: dict | None = None) -> None:
    """Abort if the bounty or its kit demands any payment to enter.

    $0 spend is a hard rule: an entry fee, deposit or stake aborts the run.
    """
    haystacks = []
    for source in (bounty or {}, kit_manifest or {}):
        for key in ("title", "summary", "description", "notes", "terms",
                    "entry_fee", "fee", "price", "cost"):
            value = source.get(key)
            if value is not None:
                haystacks.append(str(value).lower())
    # A numeric entry fee > 0 is a fee, whatever it is called.
    for source in (bounty or {}, kit_manifest or {}):
        for key in ("entry_fee", "fee", "price", "cost", "pot_entry_fee"):
            value = source.get(key)
            if isinstance(value, (int, float)) and value > 0:
                raise GuardrailViolation(
                    f"entry demands payment: {key}={value} (bounty "
                    f"{bounty.get('slug', 'unknown')})")
    joined = " | ".join(haystacks)
    for marker in FEE_MARKERS:
        if marker in joined:
            raise GuardrailViolation(
                f"entry demands payment (marker {marker!r}) "
                f"(bounty {bounty.get('slug', 'unknown')})")


def check_write_allowed(kind: str) -> None:
    """Only a GitHub repo create and a make.fun submission may write out."""
    if kind not in ALLOWED_WRITES:
        raise GuardrailViolation(
            f"outbound write {kind!r} is not allowed; allowed writes are "
            f"{list(ALLOWED_WRITES)}")


def sha256_file(path: str) -> str:
    """Hex SHA-256 of a file (used to prove two runs are byte-identical)."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_output(output_path: str, gate: dict) -> dict:
    """Check a built program's output against the bounty gate.

    Gate fields (all optional except the file itself existing):
      max_bytes   — output must be <= this many bytes
      max_chars   — output text must be <= this many characters
      min_chars   — output text must be >= this many characters
      encoding    — must decode as this encoding (default utf-8)
      must_contain — list of substrings that must appear in the output
    Returns a report dict. Raises GuardrailViolation on failure.
    """
    if not os.path.isfile(output_path):
        raise GuardrailViolation(f"gate output missing: {output_path}")
    size = os.path.getsize(output_path)
    max_bytes = gate.get("max_bytes")
    if max_bytes is not None and size > max_bytes:
        raise GuardrailViolation(
            f"gate output {size} bytes exceeds max_bytes={max_bytes}")
    encoding = gate.get("encoding", "utf-8")
    try:
        with open(output_path, encoding=encoding) as fh:
            text = fh.read()
    except (UnicodeDecodeError, OSError) as exc:
        raise GuardrailViolation(
            f"gate output is not valid {encoding}: {exc}") from exc
    max_chars = gate.get("max_chars")
    if max_chars is not None and len(text) > max_chars:
        raise GuardrailViolation(
            f"gate output {len(text)} chars exceeds max_chars={max_chars}")
    min_chars = gate.get("min_chars", 1)
    if len(text) < min_chars:
        raise GuardrailViolation(
            f"gate output {len(text)} chars is below min_chars={min_chars}")
    for required in gate.get("must_contain") or []:
        if required not in text:
            raise GuardrailViolation(
                f"gate output is missing required text {required!r}")
    return {"path": output_path, "bytes": size, "chars": len(text),
            "sha256": sha256_file(output_path)}
