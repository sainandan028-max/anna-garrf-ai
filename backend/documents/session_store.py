"""Session-isolated storage for extracted documents and indexed RAG chunks."""

import re
import threading
import time
from dataclasses import dataclass, field

from ..config import settings
from ..schemas.documents import DocumentChunk, DocumentIR


def sanitize_session_id(session_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "", session_id or "")
    return cleaned[:64] or "default"


@dataclass
class SessionWorkspace:
    documents: dict[str, DocumentIR] = field(default_factory=dict)
    chunks: list[DocumentChunk] = field(default_factory=list)
    last_accessed: float = field(default_factory=time.time)


class SessionDocumentStore:
    """Keeps uploaded documents and retrieval chunks isolated per user session with TTL eviction."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, SessionWorkspace] = {}

    def _evict_expired_locked(self) -> None:
        ttl = max(60, int(settings.session_ttl_seconds))
        cutoff = time.time() - ttl
        stale = [sid for sid, ws in self._sessions.items() if ws.last_accessed < cutoff]
        for sid in stale:
            self._sessions.pop(sid, None)

    def cleanup_expired(self) -> int:
        with self._lock:
            before = len(self._sessions)
            self._evict_expired_locked()
            return before - len(self._sessions)

    def add_document(self, session_id: str, doc: DocumentIR, chunks: list[DocumentChunk]) -> None:
        sid = sanitize_session_id(session_id)
        with self._lock:
            self._evict_expired_locked()
            ws = self._sessions.setdefault(sid, SessionWorkspace())
            ws.documents[doc.doc_id] = doc
            ws.chunks.extend(chunks)
            ws.last_accessed = time.time()

    def list_documents(self, session_id: str) -> list[DocumentIR]:
        sid = sanitize_session_id(session_id)
        with self._lock:
            ws = self._sessions.get(sid)
            return list(ws.documents.values()) if ws else []

    def get_document(self, session_id: str, doc_id: str) -> DocumentIR | None:
        sid = sanitize_session_id(session_id)
        with self._lock:
            ws = self._sessions.get(sid)
            return ws.documents.get(doc_id) if ws else None

    def get_chunks(self, session_id: str, doc_id: str | None = None) -> list[DocumentChunk]:
        sid = sanitize_session_id(session_id)
        with self._lock:
            ws = self._sessions.get(sid)
            if not ws:
                return []
            if doc_id:
                return [c for c in ws.chunks if c.doc_id == doc_id]
            return list(ws.chunks)

    def delete_document(self, session_id: str, doc_id: str) -> bool:
        sid = sanitize_session_id(session_id)
        with self._lock:
            ws = self._sessions.get(sid)
            if not ws or doc_id not in ws.documents:
                return False
            del ws.documents[doc_id]
            ws.chunks = [c for c in ws.chunks if c.doc_id != doc_id]
            return True

    def delete_session(self, session_id: str) -> bool:
        sid = sanitize_session_id(session_id)
        with self._lock:
            return self._sessions.pop(sid, None) is not None


document_store = SessionDocumentStore()
