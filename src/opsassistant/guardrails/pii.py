"""Regex redaction of personal data and secrets.

Deterministic and deliberately simple: it catches the common shapes (emails, phone
numbers, labelled person fields, password-like values, well-known key and token
formats). Anything it misses is still protected by the gates further down.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

EMAIL = "[EMAIL]"
PHONE = "[PHONE]"
PERSON = "[PERSON]"
SECRET = "[SECRET]"

_EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")

# Digits with optional spaces or dashes; filtered by digit count in _redact_phone.
_PHONE_RE = re.compile(r"(?<![\w-])\+?\d[\d -]{6,}\d(?![\w-])")
_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

# A label that names a person, then the rest of the line.
_PERSON_FIELD_RE = re.compile(
    r"(?im)^(\s*(?:name|full name|contact|contact person|manager|employee)\s*:\s*)(\S.*)$"
)

# Labelled secrets: the value is redacted only when it looks like a secret
# (at least 6 characters with a digit or a symbol), so "my password is expired" stays.
_LABELLED_SECRET_RE = re.compile(
    r"(?i)\b(password|passwd|pwd|passcode|pin|secret|api[_-]?key|access[_-]?key|token)"
    r"(\s*(?:is|=|:)\s*)(\S+)"
)
_KNOWN_SECRET_RES = [
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),  # AWS access key ID
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),  # GitHub token
    re.compile(r"\bsk-[A-Za-z0-9-]{16,}\b"),  # "sk-" style API keys
    re.compile(r"\beyJ[\w-]+\.eyJ[\w-]+\.[\w-]+"),  # JWT
    re.compile(r"(?i)(?<=\bbearer )[\w.~+/-]{16,}=*"),  # bearer token
]


@dataclass(frozen=True)
class Redaction:
    text: str
    found_secret: bool


def _looks_like_secret(value: str) -> bool:
    return len(value) >= 6 and bool(re.search(r"[\d\W_]", value))


def _redact_phone(match: re.Match[str]) -> str:
    candidate = match.group(0)
    digits = sum(char.isdigit() for char in candidate)
    if _ISO_DATE_RE.fullmatch(candidate.strip()) or not 8 <= digits <= 15:
        return candidate
    return PHONE


def redact(text: str) -> Redaction:
    found_secret = False

    def labelled_secret(match: re.Match[str]) -> str:
        nonlocal found_secret
        label, separator, value = match.groups()
        if value == SECRET or not _looks_like_secret(value):
            return match.group(0)
        found_secret = True
        return f"{label}{separator}{SECRET}"

    def known_secret(match: re.Match[str]) -> str:
        nonlocal found_secret
        found_secret = True
        return SECRET

    for pattern in _KNOWN_SECRET_RES:
        text = pattern.sub(known_secret, text)
    text = _LABELLED_SECRET_RE.sub(labelled_secret, text)
    text = _EMAIL_RE.sub(EMAIL, text)
    text = _PERSON_FIELD_RE.sub(lambda m: f"{m.group(1)}{PERSON}", text)
    text = _PHONE_RE.sub(_redact_phone, text)
    return Redaction(text=text, found_secret=found_secret)
