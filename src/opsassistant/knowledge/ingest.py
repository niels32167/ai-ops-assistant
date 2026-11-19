"""Runbook ingestion: markdown files with front matter, one chunk per section.

A chunk's ID is ``<runbook_id>#<section>``, where the section is the heading as a
slug ("Checks (read-only)" becomes "checks"), so citations stay stable when a
section's wording changes.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import yaml

from opsassistant.models import RunbookChunk

_FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_SECTION = re.compile(r"^## +(.+)$", re.MULTILINE)


class RunbookFormatError(ValueError):
    pass


def section_slug(heading: str) -> str:
    without_note = re.sub(r"\(.*?\)", "", heading)
    return re.sub(r"[^a-z0-9]+", "-", without_note.lower()).strip("-")


def parse_runbook(text: str, source: str = "<runbook>") -> list[RunbookChunk]:
    match = _FRONT_MATTER.match(text)
    if match is None:
        raise RunbookFormatError(f"{source}: no front matter")
    meta = yaml.safe_load(match.group(1))
    for key in ("id", "title", "owner", "last_reviewed"):
        if key not in meta:
            raise RunbookFormatError(f"{source}: front matter has no '{key}'")
    body = _COMMENT.sub("", text[match.end() :])

    headings = list(_SECTION.finditer(body))
    chunks = []
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(body)
        content = body[heading.end() : end].strip()
        if not content:
            continue
        chunks.append(
            RunbookChunk(
                chunk_id=f"{meta['id']}#{section_slug(heading.group(1))}",
                runbook_id=meta["id"],
                title=meta["title"],
                section=heading.group(1).strip(),
                text=content,
                systems=list(meta.get("systems", [])),
                tags=list(meta.get("tags", [])),
                owner=meta["owner"],
                last_reviewed=date.fromisoformat(str(meta["last_reviewed"])),
            )
        )
    return chunks


def load_runbooks(directory: Path) -> list[RunbookChunk]:
    """Every runbook in the folder; files starting with '_' (the template) are skipped."""
    chunks: list[RunbookChunk] = []
    for path in sorted(directory.glob("*.md")):
        if not path.name.startswith("_"):
            chunks.extend(parse_runbook(path.read_text(encoding="utf-8"), path.name))
    return chunks
