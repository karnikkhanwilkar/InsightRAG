def fake_gemini(monkeypatch, api, *replies):
    replies = list(replies)
    prompts = []

    def generate(prompt):
        prompts.append(prompt)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(api.main.llm, "_generate", generate)
    return prompts


def test_answer_has_citations_and_is_charged_once(api, monkeypatch):
    fake_gemini(monkeypatch, api, ("Paris [2]. Also [9].", 100, 20))
    body = api.post("/query", json={"question": "Capital?", "source_filter": ["a.pdf"]}).json()
    # [9] points at no chunk, so it must not become a citation
    assert [c["number"] for c in body["citations"]] == [2]
    assert body["citations"][0]["content"] == "chunk 1"
    assert api.db.search_args == ("user-1", 8, ["a.pdf"])
    assert api.db.charged == [120]


def test_only_reranked_chunks_reach_the_prompt(api, monkeypatch):
    prompts = fake_gemini(monkeypatch, api, ("ok [1]", 1, 1))
    api.post("/query", json={"question": "Anything"})
    assert "chunk 3" in prompts[0] and "chunk 4" not in prompts[0]


def test_model_failure_is_an_error_and_costs_nothing(api, monkeypatch):
    fake_gemini(monkeypatch, api, RuntimeError("secret detail"))
    response = api.post("/query", json={"question": "Capital?"})
    assert response.status_code == 500
    assert "secret detail" not in response.text
    assert api.db.charged == []


def test_search_failure_is_not_answered_with_random_chunks(api, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("database down")

    monkeypatch.setattr(api.db, "similarity_search", broken)
    assert api.post("/query", json={"question": "Capital?"}).status_code == 500


def test_general_knowledge_answer_is_labelled(api, monkeypatch):
    fake_gemini(
        monkeypatch, api,
        ("I couldn't find relevant information in the provided documents.", 100, 10),
        ("Based on general knowledge: Paris", 30, 5),
    )
    body = api.post("/query", json={"question": "Capital?"}).json()
    assert body["warning"] and body["citations"] == []
    assert api.db.charged == [145]


def test_no_credits_is_rejected(api):
    api.db.credits = 0
    assert api.post("/query", json={"question": "Capital?"}).status_code == 403


def test_large_upload_is_rejected(api):
    data = b"x" * (api.main.settings.max_file_size_bytes + 1)
    assert api.post("/ingest", files={"file": ("big.txt", data)}).status_code == 413


def test_sign_in_is_required(api):
    api.main.app.dependency_overrides.clear()
    assert api.post("/query", json={"question": "Capital?"}).status_code in (401, 403)
