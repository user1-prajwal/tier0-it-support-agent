"""warm() must load BOTH models: the reranker is the one ingestion never touches."""

from app import warmup
from app.config import Settings


def test_warming_up_loads_the_embedder_and_the_reranker(monkeypatch):
    loaded = []
    monkeypatch.setattr(warmup, "load_embedder", lambda s: loaded.append("embedder"))
    monkeypatch.setattr(warmup, "load_reranker", lambda s: loaded.append("reranker"))

    warmup.warm(Settings(_env_file=None, database_url="postgresql+psycopg://unused"))

    assert loaded == ["embedder", "reranker"]