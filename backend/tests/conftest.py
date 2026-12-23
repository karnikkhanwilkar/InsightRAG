import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Fake values, so tests never use real accounts
os.environ.update(
    SUPABASE_URL="http://localhost:54321",
    SUPABASE_SERVICE_KEY="eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoidGVzdCJ9.test",
    GOOGLE_API_KEY="test",
    COHERE_API_KEY="test",
)


@pytest.fixture
def api(monkeypatch):
    """The FastAPI app with a signed-in user and no external services."""
    from fastapi.testclient import TestClient
    import main

    class FakeDB:
        def __init__(self):
            self.docs = [{"content": f"chunk {i}", "source": "a.pdf", "section": ""} for i in range(8)]
            self.credits = 5.0
            self.charged = []
            self.search_args = None

        def get_user_profile(self, user_id):
            return {"credits_remaining": self.credits}

        def similarity_search(self, embedding, user_id, top_k, source_filter):
            self.search_args = (user_id, top_k, source_filter)
            return self.docs

        def deduct_credits(self, user_id, tokens, question):
            self.charged.append(tokens)
            return {"credits_deducted": tokens / 1000, "credits_remaining": self.credits - tokens / 1000}

    db = FakeDB()
    monkeypatch.setattr(main, "db", db)
    monkeypatch.setattr(main.embedder, "embed_query", lambda q: [0.0] * 768)
    monkeypatch.setattr(main.reranker, "rerank", lambda q, docs, top_k: docs[:top_k])
    main.app.dependency_overrides[main.get_current_user] = lambda: {"sub": "user-1", "email": "a@b.c"}
    client = TestClient(main.app)
    client.db, client.main = db, main
    yield client
    main.app.dependency_overrides.clear()
