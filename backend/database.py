import logging
import uuid
from typing import List, Dict, Optional

from supabase import create_client, Client

from config import get_settings

logger = logging.getLogger(__name__)


class VectorDatabase:
    def __init__(self):
        self.settings = get_settings()
        self.client: Client = create_client(
            self.settings.supabase_url,
            self.settings.supabase_service_key
        )
        self.table_name = "documents"
    
    def delete_by_source(self, source: str, user_id: str):
        """Delete all documents with the given source for a specific user."""
        self.client.table(self.table_name).delete().eq("source", source).eq("user_id", user_id).execute()
    
    def upsert_documents(self, chunks: List[Dict], embeddings: List[List[float]], user_id: str):
        """
        Upsert document chunks with embeddings into the database.
        First deletes existing records with the same source for this user.
        """
        if not chunks or not embeddings:
            return
        
        # Delete existing documents from this source for this user
        source = chunks[0]["source"]
        self.delete_by_source(source, user_id)
        
        # Prepare records
        records = []
        for chunk, embedding in zip(chunks, embeddings):
            record = {
                "id": str(uuid.uuid4()),
                "content": chunk["content"],
                "embedding": embedding,
                "source": chunk["source"],
                "title": chunk["title"],
                "section": chunk.get("section", ""),
                "chunk_index": chunk["chunk_index"],
                "user_id": user_id
            }
            records.append(record)
        
        # Insert in batches
        batch_size = 100
        for i in range(0, len(records), batch_size):
            batch = records[i:i + batch_size]
            self.client.table(self.table_name).insert(batch).execute()
        
        # Update storage used
        self._update_storage_used(user_id)
    
    def similarity_search(self, query_embedding: List[float], user_id: str, top_k: int = 8, source_filter: Optional[List[str]] = None) -> List[Dict]:
        """
        Search the user's own chunks by cosine similarity.
        The source filter runs inside the SQL query, before the top_k limit.
        """
        result = self.client.rpc(
            "match_documents",
            {
                "query_embedding": query_embedding,
                "p_user_id": user_id,
                "match_count": top_k,
                "p_sources": source_filter or None
            }
        ).execute()
        return result.data or []
    
    def get_all_sources(self, user_id: str) -> List[str]:
        """Get all unique sources for a specific user."""
        result = self.client.table(self.table_name).select("source").eq("user_id", user_id).execute()
        if result.data:
            sources = list(set([doc["source"] for doc in result.data]))
            return sources
        return []
    
    def get_source_details(self, user_id: str) -> List[Dict]:
        """Get detailed info about each source for a user (name, chunk count, dates)."""
        result = self.client.table(self.table_name).select(
            "source, created_at"
        ).eq("user_id", user_id).order("created_at", desc=True).execute()
        
        if not result.data:
            return []
        
        # Aggregate by source
        source_map = {}
        for doc in result.data:
            src = doc["source"]
            if src not in source_map:
                source_map[src] = {
                    "source": src,
                    "chunk_count": 0,
                    "created_at": doc["created_at"]
                }
            source_map[src]["chunk_count"] += 1
        
        return list(source_map.values())
    
    # ---- User Profile Methods ----
    
    def get_user_profile(self, user_id: str) -> Optional[Dict]:
        """Get user profile, refreshing credits if 48 hours have passed."""
        self.client.rpc("refresh_credits_if_needed", {"p_user_id": user_id}).execute()
        result = self.client.table("user_profiles").select("*").eq("id", user_id).limit(1).execute()
        return result.data[0] if result.data else None
    
    def deduct_credits(self, user_id: str, tokens_used: int, question_preview: str) -> Dict:
        """
        Deduct credits based on tokens used. Returns updated profile info.
        Formula: credits_deducted = tokens_used / tokens_per_credit
        """
        credits_deducted = tokens_used / self.settings.tokens_per_credit
        
        # One SQL function updates the balance and logs it, so parallel queries
        # cannot overwrite each other's deduction
        result = self.client.rpc(
            "deduct_credits",
            {
                "p_user_id": user_id,
                "p_tokens": tokens_used,
                "p_credits": credits_deducted,
                "p_question": (question_preview or "")[:100]
            }
        ).execute()
        if result.data is None:
            raise ValueError("User profile not found")
        
        return {
            "credits_deducted": round(credits_deducted, 4),
            "credits_remaining": round(float(result.data), 4)
        }
    
    def get_credit_history(self, user_id: str, limit: int = 20) -> List[Dict]:
        """Get credit transaction history for a user."""
        result = self.client.table("credit_transactions").select("*").eq(
            "user_id", user_id
        ).order("created_at", desc=True).limit(limit).execute()
        return result.data if result.data else []
    
    def _update_storage_used(self, user_id: str):
        """Recalculate and update storage used for a user."""
        try:
            # Get total content size for this user's documents
            docs = self.client.table(self.table_name).select("content").eq("user_id", user_id).execute()
            total_bytes = sum(len(doc["content"].encode("utf-8")) for doc in docs.data) if docs.data else 0
            
            self.client.table("user_profiles").update({
                "storage_used_bytes": total_bytes
            }).eq("id", user_id).execute()
        except Exception:
            logger.exception("Could not update storage usage")
