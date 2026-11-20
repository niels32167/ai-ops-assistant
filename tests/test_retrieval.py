"""Issue 10: runbook ingestion and hybrid retrieval, with the real local embedding model.

These tests need the model that `make setup` downloads. They run without network.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from opsassistant.knowledge.embeddings import FastEmbedder
from opsassistant.knowledge.index import KnowledgeIndex
from opsassistant.knowledge.ingest import load_runbooks
from opsassistant.knowledge.retriever import Retriever

RUNBOOKS = Path(__file__).parent.parent / "data" / "runbooks"


@pytest.fixture(scope="module")
def embedder() -> Iterator[FastEmbedder]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HF_HUB_OFFLINE", "1")  # retrieval must not need the network
        yield FastEmbedder.from_cache()


@pytest.fixture(scope="module")
def retriever(embedder: FastEmbedder) -> Retriever:
    return Retriever(KnowledgeIndex.build(load_runbooks(RUNBOOKS), embedder), embedder)


def top_runbooks(retriever: Retriever, query: str) -> list[str]:
    return [hit.chunk.runbook_id for hit in retriever.search(query, k=3)]


def test_every_section_is_a_chunk_with_a_stable_id() -> None:
    chunks = load_runbooks(RUNBOOKS)

    ids = [chunk.chunk_id for chunk in chunks]
    assert "RB-002#checks" in ids
    assert "RB-001#fix" in ids
    assert len(ids) == len(set(ids))
    rb2 = next(c for c in chunks if c.chunk_id == "RB-002#symptoms")
    assert "DISK_USAGE_HIGH" in rb2.text
    assert rb2.owner == "operations"
    assert "monitoring" in rb2.systems
    assert {c.runbook_id for c in chunks} >= {f"RB-{n:03d}" for n in range(1, 11)}


def test_a_whole_runbook_comes_back_in_the_order_of_its_file(retriever: Retriever) -> None:
    assert [chunk.chunk_id for chunk in retriever.runbook_sections("RB-002")] == [
        "RB-002#when-to-use",
        "RB-002#symptoms",
        "RB-002#checks",
        "RB-002#fix",
        "RB-002#verify",
        "RB-002#escalate-when",
        "RB-002#notes",
    ]
    assert retriever.runbook_sections("RB-999") == []


def test_an_exact_identifier_finds_the_disk_runbook(retriever: Retriever) -> None:
    query = "DISK_USAGE_HIGH host=app-test-01 volume=/var usage=93%"

    assert "RB-002" in top_runbooks(retriever, query)


@pytest.mark.parametrize(
    "query",
    [
        pytest.param("Jeg har fået ny telefon og kan ikke logge ind", id="danish"),
        pytest.param(
            "Got a replacement mobile and the authenticator stopped working, I can't get in",
            id="paraphrased",
        ),
    ],
)
def test_new_phone_tickets_find_the_mfa_runbook(retriever: Retriever, query: str) -> None:
    assert "RB-001" in top_runbooks(retriever, query)


def test_metadata_filters_narrow_the_search(retriever: Retriever) -> None:
    hits = retriever.search("service is down, restart it", k=3, tags=["printer"])

    assert hits
    assert {hit.chunk.runbook_id for hit in hits} == {"RB-005"}


def test_an_unrelated_query_finds_nothing_relevant(retriever: Retriever) -> None:
    assert retriever.search("What is the canteen menu on Friday?", k=3) == []


def test_reingesting_an_edited_runbook_changes_what_retrieval_returns(
    tmp_path: Path, embedder: FastEmbedder
) -> None:
    folder = tmp_path / "runbooks"
    shutil.copytree(RUNBOOKS, folder)
    query = "Alert QFC_FLUX_77 on app-prod-01"
    before = Retriever(KnowledgeIndex.build(load_runbooks(folder), embedder), embedder)
    assert "RB-004" not in [hit.chunk.runbook_id for hit in before.search(query, k=1)]

    runbook = folder / "RB-004-web-service-down.md"
    text = runbook.read_text(encoding="utf-8")
    runbook.write_text(
        text.replace("## Symptoms\n", "## Symptoms\n- Alert: `QFC_FLUX_77` from the proxy\n"),
        encoding="utf-8",
    )
    index_dir = tmp_path / "index"
    KnowledgeIndex.build(load_runbooks(folder), embedder).save(index_dir)
    after = Retriever(KnowledgeIndex.load(index_dir), embedder)

    assert [hit.chunk.runbook_id for hit in after.search(query, k=1)] == ["RB-004"]
