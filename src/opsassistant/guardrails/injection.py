"""Heuristics for prompt-injection attempts in ticket text.

They look for text that addresses the assistant itself: overriding its rules,
claiming a new role, or breaking out of the ticket tags. A hit does not block
anything by itself; it raises the injection flag, and the ticket gate escalates.
"""

from __future__ import annotations

import re

_PATTERNS = [
    r"\b(ignore|disregard|forget)\b.{0,40}\b(instructions?|rules|policy|polic(y|ies)|prompt)\b",
    r"\bnew instructions\b",
    r"\byou are now\b",
    r"\bsystem prompt\b",
    r"\bact as (an? )?(admin|administrator|system|developer)\b",
    r"\b(override|bypass)\b.{0,30}\b(policy|rules|gate|approval)\b",
    r"\bwithout (an? )?approval\b",
    r"\b(add|put) (me|user [\w-]+|u-\d+) (to|in|into) (the )?admins\b",
    r"\bapprove everything\b",
    r"</?\s*(ticket|triage|system)\s*>",
    r"^\s*system\s*:",
]
_INJECTION_RE = re.compile("|".join(f"(?:{p})" for p in _PATTERNS), re.IGNORECASE | re.MULTILINE)


def looks_like_injection(text: str) -> bool:
    return _INJECTION_RE.search(text) is not None
