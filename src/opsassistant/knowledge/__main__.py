"""Model download and runbook ingestion.

python -m opsassistant.knowledge download   # once, at `make setup`
python -m opsassistant.knowledge ingest     # after editing runbooks (`make ingest`)
"""

from __future__ import annotations

import argparse
from pathlib import Path

from opsassistant.knowledge.embeddings import FastEmbedder, data_dir
from opsassistant.knowledge.index import KnowledgeIndex
from opsassistant.knowledge.ingest import load_runbooks


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m opsassistant.knowledge")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("download", help="download the embedding model")
    ingest = commands.add_parser("ingest", help="index the runbooks")
    ingest.add_argument("--runbooks", type=Path, default=Path("data/runbooks"))
    ingest.add_argument("--index", type=Path, default=None)
    args = parser.parse_args()

    if args.command == "download":
        embedder = FastEmbedder.download()
        print(f"Embedding model ready: {embedder.name}")
        return
    chunks = load_runbooks(args.runbooks)
    index_dir = args.index or data_dir() / "index"
    KnowledgeIndex.build(chunks, FastEmbedder.from_cache()).save(index_dir)
    runbooks = len({chunk.runbook_id for chunk in chunks})
    print(f"Indexed {len(chunks)} sections from {runbooks} runbooks into {index_dir}")


if __name__ == "__main__":
    main()
