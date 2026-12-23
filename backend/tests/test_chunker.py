from chunker import TextChunker


def test_long_text_without_punctuation_is_split():
    chunker = TextChunker(chunk_size=100, overlap=15)
    words = [f"word{i}" for i in range(600)]
    chunks = chunker.chunk_text(" ".join(words), source="a.pdf")
    assert len(chunks) > 5
    # Joining text can shift token boundaries slightly
    assert all(chunker.count_tokens(c["content"]) <= 105 for c in chunks)
    assert [c["chunk_index"] for c in chunks] == list(range(len(chunks)))
    assert "word0 " in chunks[0]["content"] and "word599" in chunks[-1]["content"]


def test_consecutive_chunks_overlap():
    chunker = TextChunker(chunk_size=50, overlap=10)
    text = "\n\n".join(f"Paragraph {i} talks about topic {i} in one short line." for i in range(20))
    first, second = chunker.chunk_text(text, source="a.txt")[:2]
    assert first["content"][-20:] in second["content"]
