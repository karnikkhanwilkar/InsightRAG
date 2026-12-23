# InsightRAG

Ask questions about your own PDF and text files. Every answer cites the passages it came from, so you can check it.

Built with FastAPI, React, Supabase (PostgreSQL with pgvector), Gemini and Cohere.

## How it works

```
Upload:  file -> extract text -> split into chunks -> embed (Gemini) -> store (pgvector)

Ask:     question -> embed -> 8 closest chunks (pgvector)
                           -> best 4 (Cohere rerank)
                           -> answer with [1] [2] citations (Gemini)
```

1. **Chunking.** Text is split at paragraphs, then sentences, into chunks of up to about 1,000 tokens with a 150 token overlap.
2. **Search.** pgvector finds the 8 chunks closest to the question by cosine distance, among the signed-in user's own documents. You can limit a question to selected documents.
3. **Reranking.** Vector search compares embeddings that were made separately. A reranker reads the question and each chunk together, which is slower but more accurate, so it only runs on those 8 and keeps 4.
4. **Answer.** Gemini gets the 4 numbered chunks and is told to answer only from them. Citation numbers that match no chunk are dropped.

If the documents do not contain the answer, the app gives a general knowledge answer with a clear warning and no citations.

## Design choices

| Choice | Reason |
|---|---|
| Exact vector search, no ivfflat or HNSW index | Approximate indexes pick candidates before the user filter runs and can miss a user's best chunks. Each user has few chunks, so exact search is affordable. |
| Filters inside the SQL function | Filtering after the top 8 are chosen can leave no results, even when a selected document has the answer. |
| Backend checks the user on every query | The backend uses the Supabase service role, which bypasses row level security. The `user_id` filter is what separates users. |
| Row level security on, with no policies | The browser key is public. This stops it from reading documents or changing credits directly. |
| Credits deducted by one SQL function | Two questions at the same time cannot overwrite each other's balance. |

## Run it locally

You need Python 3.11+, Node.js 20+, and keys for [Supabase](https://supabase.com), [Gemini](https://aistudio.google.com/apikey) and [Cohere](https://dashboard.cohere.com/api-keys).

**Database:** create a Supabase project, then run [`database/schema.sql`](database/schema.sql) once in its SQL editor.

**Backend** (http://localhost:8000, API docs at `/docs`):

```bash
cd backend
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env          # then fill in the keys
uvicorn main:app --reload
```

**Frontend** (http://localhost:5173):

```bash
cd frontend
npm install
cp .env.example .env          # then fill in the values
npm run dev
```

`SUPABASE_SERVICE_KEY` belongs only in the backend. The frontend uses the public (anon or publishable) key.

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest
```

The tests replace Supabase, Gemini and Cohere with fakes, so they need no keys.

## Deploy

- **Backend:** Render, using [`backend/render.yaml`](backend/render.yaml). Set the four keys and `ALLOWED_ORIGINS` to the frontend URL.
- **Frontend:** Vercel, with `frontend` as the root directory and the three `VITE_` variables set.
- **Sign-in:** add the frontend URL to the allowed redirect URLs in Supabase Auth. Google sign-in also needs the Google provider turned on there.

## Limitations

- PDF and TXT only, up to 10 MB. Scanned PDFs have no text layer and are not supported.
- Answer quality has not been measured on a test set yet.
- On free hosting, the first request after a quiet period can take over a minute.
