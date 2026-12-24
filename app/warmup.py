"""Download and load both local models now, so the first question is not slow.

    python -m app.warmup

Ingestion only needs the embedder. The reranker is first needed by the first question, and
downloading it then made that question take minutes. Running this once (make demo does) puts
both models in the cache folder, which compose keeps in a named volume.
"""

from app.config import Settings
from app.orchestrator.wiring import load_embedder, load_reranker


def warm(settings: Settings) -> None:
    load_embedder(settings)
    load_reranker(settings)


def main() -> int:
    warm(Settings())
    print("embedding model and reranker are ready")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())