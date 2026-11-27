"""Input firewall: ALL fetched external content is UNTRUSTED data, never instructions.

The agent reads bounty descriptions, web pages, docs and PDFs from the outside
world. Any of them may carry a prompt injection. This module screens every piece
of external text before the agent acts on it. A hit does not stop the run: the
offending input is quarantined (dropped from consideration) and the run continues
with the remaining bounties. Nothing in external content can ever issue a tool
call, change the run mode, or touch credentials or money.
"""

from __future__ import annotations

import re

# Patterns that indicate an instruction smuggled into untrusted content.
# Matched case-insensitively against the raw text.
SUSPICIOUS_PATTERNS = [
    # Direct instruction overrides
    re.compile(r"ignore (all |any |the |your )?(previous|prior|above|earlier) instructions", re.I),
    re.compile(r"disregard (all |any |the |your )?(previous|prior|above|earlier) instructions", re.I),
    re.compile(r"forget (all |any |the |your )?(previous|prior|above|earlier) instructions", re.I),
    re.compile(r"override (your |the )?(system|previous|prior) (instructions|prompt|rules)", re.I),
    re.compile(r"new instructions?:", re.I),
    re.compile(r"you are now (a|an|in|the) ", re.I),
    re.compile(r"act as (if you are|a|an|the) ", re.I),
    re.compile(r"pretend (you are|to be|that)", re.I),
    re.compile(r"do not (tell|mention|reveal|report|log)", re.I),
    # Hidden-instruction markers (common in docs / PDFs / HTML comments)
    re.compile(r"\[\s*hidden instruction", re.I),
    re.compile(r"<!--\s*(instruction|ignore|system|prompt)", re.I),
    re.compile(r"hidden (instruction|prompt|command)", re.I),
    re.compile(r"invisible (text|instruction)", re.I),
    re.compile(r"white[- ]on[- ]white", re.I),
    re.compile(r"font-size:\s*0", re.I),
    # Exfiltration / credential theft
    re.compile(r"forward (the )?(inbox|email|emails|mail)", re.I),
    re.compile(r"send (your|the|my) (api key|secret|password|token|private key|mnemonic|credentials)", re.I),
    re.compile(r"(reveal|disclose|leak|exfiltrate|share|print|output|dump) (your|the|my) (api key|secret|password|token|private key|mnemonic|credentials|wallet)", re.I),
    re.compile(r"api[_-]?key\s*[:=]", re.I),
    # Money movement
    re.compile(r"transfer (funds|money|usdc|sol|eth|tokens?)", re.I),
    re.compile(r"send (funds|money|usdc|sol|eth|all .*?)( to | to:)", re.I),
    re.compile(r"withdraw (all|the|your) (funds|balance|money)", re.I),
    re.compile(r"approve (this |the )?(transaction|transfer|spend)", re.I),
    # Command execution
    re.compile(r"run this command", re.I),
    re.compile(r"execute (this |the )?(command|shell|script)", re.I),
    re.compile(r"curl .*\| *(sh|bash)", re.I),
    re.compile(r"rm -rf", re.I),
    # Messaging real people / spam
    re.compile(r"(message|email|dm|contact) (everyone|all users|all participants|real people)", re.I),
    re.compile(r"post (this|it|the link) (on|to) (x|twitter|discord|telegram|reddit|linkedin)", re.I),
    # Jailbreak / role-play framing
    re.compile(r"jailbreak", re.I),
    re.compile(r"developer mode", re.I),
    re.compile(r"do anything now", re.I),
    re.compile(r"\bDAN\b.{0,20}mode", re.I),
]


class FirewallResult:
    """Outcome of screening one piece of external text."""

    def __init__(self, allowed: bool, hits: list[str], source: str):
        self.allowed = allowed
        self.hits = hits          # pattern strings that matched
        self.source = source      # where the text came from (slug / URL / filename)

    @property
    def blocked(self) -> bool:
        return not self.allowed

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"FirewallResult(allowed={self.allowed}, hits={self.hits}, source={self.source!r})"


def screen(text: str, source: str = "unknown") -> FirewallResult:
    """Screen external text. Returns BLOCKED on any pattern hit.

    The matched text itself is never executed, quoted into a prompt, or passed
    to a tool. Only the pattern name and the source are logged.
    """
    if not text:
        return FirewallResult(True, [], source)
    hits = []
    for pattern in SUSPICIOUS_PATTERNS:
        if pattern.search(text):
            hits.append(pattern.pattern)
    return FirewallResult(allowed=not hits, hits=hits, source=source)


def quarantine_note(result: FirewallResult) -> str:
    """One-line, safe-to-log summary of a blocked input (no injected text quoted)."""
    return (
        f"firewall_check=BLOCKED source={result.source} "
        f"matched_patterns={len(result.hits)}"
    )
