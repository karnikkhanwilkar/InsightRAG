from typing import List

from google import genai
from google.genai import types

from config import get_settings

BATCH_SIZE = 50


class Embedder:
    def __init__(self):
        self.settings = get_settings()
        self.client = genai.Client(api_key=self.settings.google_api_key)

    def _embed(self, texts: List[str], task_type: str) -> List[List[float]]:
        result = self.client.models.embed_content(
            model=self.settings.embedding_model,
            contents=texts,
            config=types.EmbedContentConfig(
                task_type=task_type,
                output_dimensionality=self.settings.embedding_dimension,
            ),
        )
        if len(result.embeddings) != len(texts):
            raise RuntimeError("Embedding API returned an unexpected number of vectors")
        return [embedding.values for embedding in result.embeddings]

    def embed_texts(self, texts: List[str]) -> List[List[float]]:
        """Embed document chunks in batches."""
        embeddings = []
        for i in range(0, len(texts), BATCH_SIZE):
            embeddings.extend(self._embed(texts[i:i + BATCH_SIZE], "RETRIEVAL_DOCUMENT"))
        return embeddings

    def embed_query(self, query: str) -> List[float]:
        """Embed a question. Queries and documents use different task types."""
        return self._embed([query], "RETRIEVAL_QUERY")[0]
