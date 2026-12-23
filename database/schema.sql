-- Enable pgvector extension
CREATE EXTENSION IF NOT EXISTS vector;

-- ============================================
-- USER PROFILES TABLE
-- ============================================
CREATE TABLE IF NOT EXISTS user_profiles (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    credits_remaining FLOAT NOT NULL DEFAULT 5.0,
    credits_last_refreshed_at TIMESTAMP WITH TIME ZONE DEFAULT TIMEZONE('utc', NOW()),
    storage_used_bytes BIGINT NOT NULL DEFAULT 0,
    max_storage_bytes BIGINT NOT NULL DEFAULT 10485760,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT TIMEZONE('utc', NOW())
);

-- Auto-create profile on user signup
CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER SET search_path = ''
AS $$
BEGIN
    INSERT INTO public.user_profiles (id, email)
    VALUES (NEW.id, NEW.email);
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();

ALTER TABLE user_profiles ENABLE ROW LEVEL SECURITY;

-- ============================================
-- DOCUMENTS TABLE (with user_id)
-- ============================================
CREATE TABLE IF NOT EXISTS documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    content TEXT NOT NULL,
    embedding vector(768) NOT NULL,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    section TEXT DEFAULT '',
    chunk_index INTEGER NOT NULL,
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT TIMEZONE('utc', NOW())
);

CREATE INDEX IF NOT EXISTS idx_documents_source ON documents(source);
CREATE INDEX IF NOT EXISTS idx_documents_created_at ON documents(created_at);
CREATE INDEX IF NOT EXISTS idx_documents_user_id ON documents(user_id);

ALTER TABLE documents ENABLE ROW LEVEL SECURITY;

-- Similarity search over one user's chunks.
-- There is no approximate (ivfflat/hnsw) index on purpose: those pick candidates
-- before the user and source filters run, so they can miss a user's best chunks.
-- idx_documents_user_id narrows the rows first, then the distance is exact.
CREATE OR REPLACE FUNCTION match_documents (
    query_embedding vector(768),
    p_user_id UUID,
    match_count INT DEFAULT 8,
    p_sources TEXT[] DEFAULT NULL
)
RETURNS TABLE (
    id UUID,
    content TEXT,
    source TEXT,
    title TEXT,
    section TEXT,
    chunk_index INTEGER,
    similarity FLOAT
)
LANGUAGE sql STABLE
AS $$
    SELECT d.id, d.content, d.source, d.title, d.section, d.chunk_index,
           1 - (d.embedding <=> query_embedding) AS similarity
    FROM documents d
    WHERE d.user_id = p_user_id
      AND (p_sources IS NULL OR d.source = ANY (p_sources))
    ORDER BY d.embedding <=> query_embedding
    LIMIT match_count;
$$;

-- ============================================
-- CREDIT TRANSACTIONS TABLE
-- ============================================
CREATE TABLE IF NOT EXISTS credit_transactions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    tokens_used INTEGER NOT NULL,
    credits_deducted FLOAT NOT NULL,
    credits_remaining_after FLOAT NOT NULL,
    question_preview TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT TIMEZONE('utc', NOW())
);

CREATE INDEX IF NOT EXISTS idx_credit_transactions_user_id ON credit_transactions(user_id);
CREATE INDEX IF NOT EXISTS idx_credit_transactions_created_at ON credit_transactions(created_at);

ALTER TABLE credit_transactions ENABLE ROW LEVEL SECURITY;

-- ============================================
-- CREDIT REFRESH FUNCTION (48 hours)
-- ============================================
CREATE OR REPLACE FUNCTION refresh_credits_if_needed(p_user_id UUID)
RETURNS VOID
LANGUAGE sql
AS $$
    UPDATE user_profiles
    SET credits_remaining = 5.0,
        credits_last_refreshed_at = NOW()
    WHERE id = p_user_id
      AND (credits_last_refreshed_at IS NULL
           OR credits_last_refreshed_at <= NOW() - INTERVAL '48 hours');
$$;

-- Deducts credits and logs the transaction in one step. Returns the new balance,
-- or NULL when the user has no profile.
CREATE OR REPLACE FUNCTION deduct_credits(
    p_user_id UUID,
    p_tokens INTEGER,
    p_credits FLOAT,
    p_question TEXT
)
RETURNS FLOAT
LANGUAGE plpgsql
AS $$
DECLARE
    v_remaining FLOAT;
BEGIN
    UPDATE user_profiles
    SET credits_remaining = GREATEST(0, credits_remaining - p_credits)
    WHERE id = p_user_id
    RETURNING credits_remaining INTO v_remaining;

    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    INSERT INTO credit_transactions
        (user_id, tokens_used, credits_deducted, credits_remaining_after, question_preview)
    VALUES (p_user_id, p_tokens, p_credits, v_remaining, p_question);

    RETURN v_remaining;
END;
$$;

-- ============================================
-- ACCESS
-- ============================================
-- The browser uses Supabase only to sign in. All data goes through the backend,
-- which uses the service role. Row level security is on with no policies, so the
-- public key cannot read or change any row (including a user's own credits).
REVOKE ALL ON user_profiles, documents, credit_transactions FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON user_profiles, documents, credit_transactions TO service_role;

REVOKE EXECUTE ON FUNCTION match_documents(vector, UUID, INT, TEXT[]) FROM PUBLIC, anon, authenticated;
REVOKE EXECUTE ON FUNCTION refresh_credits_if_needed(UUID) FROM PUBLIC, anon, authenticated;
REVOKE EXECUTE ON FUNCTION deduct_credits(UUID, INTEGER, FLOAT, TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION match_documents(vector, UUID, INT, TEXT[]) TO service_role;
GRANT EXECUTE ON FUNCTION refresh_credits_if_needed(UUID) TO service_role;
GRANT EXECUTE ON FUNCTION deduct_credits(UUID, INTEGER, FLOAT, TEXT) TO service_role;
