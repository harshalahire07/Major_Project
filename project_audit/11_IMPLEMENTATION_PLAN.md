# VeriDoc – Comprehensive Implementation & System Stabilization Plan

**Document:** `project_audit/11_IMPLEMENTATION_PLAN.md`  
**Author:** Senior Software Architect, AI/ML Specialist, and Full-Stack Integration Lead  
**Scope:** Phases 1 through 13 of the System Completion Directive  
**Date:** November 2026  
**Status:** Approved for Immediate Execution  

---

## 1. Verified Issues from Discovery

Through line-by-line inspection of the backend and frontend code, the following findings from the audit are confirmed:

1. **Ingestion Pipeline Disconnect (Phase 1):**
   - In `backend/app/services/documents/service.py` (`DocumentService.upload`), a document is saved to disk and its pages are extracted into PostgreSQL, but `ChunkingService` and `RetrievalService.embed_and_index_chunks` are **never called**.
   - As a result, PDFs uploaded via the UI or API have no chunks and no vectors in FAISS. Only the standalone script `backend/ingest_pdfs.py` previously generated chunks and FAISS vectors.
   - Status transitions are incomplete: documents jump directly from `processing` to `processed` without reflecting stages like `chunking`, `embedding`, `indexing`, `ready`, or `failed`.

2. **Model Re-Instantiation Latency & Lifecycle (Phase 2):**
   - In `backend/app/api/v1/queries.py` (`submit_query`), `NLIVerificationProvider` and `OllamaQwenProvider` are instantiated inside the request handler.
   - In `backend/app/services/retrieval/service.py`, `BGEEmbeddingProvider` and `FAISSRetriever` are instantiated inside every `RetrievalService` constructor call.
   - Every full-mode query reloads the 400MB DeBERTa cross-encoder weights from disk into memory, adding 45–60 seconds of latency per query.
   - Synchronous PyTorch model inference (`bge_provider.embed_batch` and `verification_provider.predict`) runs directly on the main thread of the asyncio event loop, blocking concurrent requests.

3. **Multi-Document Filter Drop Bug (Phase 3):**
   - In `backend/app/services/pipeline/rag_service.py` (line 30) and `claim_verification_service.py` (line 36):
     ```python
     doc_id = document_ids[0] if document_ids and len(document_ids) == 1 else None
     ```
   - When more than one document is passed in `document_ids`, `doc_id` becomes `None`.
   - `RetrievalService.search` only accepts a single `document_id: uuid.UUID | None` and drops all filters when `None` is passed, searching the entire database.

4. **Missing Database Persistence for Queries, Claims & Verifications (Phase 4):**
   - Only `Document`, `Page`, and `Chunk` models exist in PostgreSQL (`backend/app/models/document.py`).
   - Queries, answers, decomposed claims, verification results, and repair history exist solely in ephemeral memory as Pydantic DTOs and are lost once the response is sent.
   - No models exist for `Query`, `Answer`, `Claim`, `VerificationResult`, or `RepairAttempt`.

5. **Repair Loop Conservatism & Reliability (Phase 5):**
   - `ClaimRepairService` bounds repairs to 2 iterations and enforces mandatory re-verification before accepting a claim.
   - However, the NLI entailment threshold is 0.70 for rewrites, causing many valid rewrites to remain `UNVERIFIABLE` (4.88% acceptance rate in M9B benchmark).
   - The pipeline correctly filters unverified claims out of the final answer, but needs clear error logging and handling.

6. **Frontend Integration & Silent Fallbacks (Phase 6):**
   - `main-frontend/veridoc/lib/api-client.ts` catches `Failed to fetch` errors and silently serves hardcoded fallback mock responses.
   - The UI does not distinguish between live AI output and demo simulation mode.
   - CORS origin in `backend/app/core/config.py` is configured for `http://localhost:5173` (Vite) while Next.js runs on `http://localhost:3000` or `http://127.0.0.1:3000`.

7. **Database & Index Reliability (Phase 7 & 8):**
   - FAISS index is written to `data/faiss/index.faiss` and `mapping.json`, but document deletion cascades in the database do not remove vectors from the FAISS index.
   - If PostgreSQL or Ollama is offline, the backend throws 500 without structured domain error responses.

---

## 2. Proposed Changes & Architecture

### Phase 1: Ingestion Pipeline Auto-Chunking & Indexing
- **Workflow:**
  `Upload PDF` $\to$ `Validate` $\to$ `Deduplicate (SHA-256)` $\to$ `Save File` $\to$ `Status: extracting` $\to$ `Extract Pages (PyMuPDF)` $\to$ `Status: chunking` $\to$ `Chunk (Tiktoken 400/60)` $\to$ `Status: embedding` $\to$ `Embed (BGE-small 384d)` $\to$ `Status: indexing` $\to$ `Insert into FAISS & mapping` $\to$ `Status: ready` (or `failed` with error message).
- **Files Modified:**
  - `backend/app/services/documents/service.py`
  - `backend/app/api/v1/documents.py`
  - `backend/app/models/document.py` (expand statuses: `uploaded`, `extracting`, `chunking`, `embedding`, `indexing`, `ready`, `failed`, `processed`)
  - `backend/app/schemas/document.py`

### Phase 2: AI Model Lifecycle & Singleton Management
- **Architecture:**
  - Implement a thread-safe, centralized `ModelRegistry` in `backend/app/core/model_registry.py`.
  - Initialize `BGEEmbeddingProvider` and `NLIVerificationProvider` once at application startup using FastAPI `lifespan`.
  - Share singletons across request handlers via FastAPI dependency injection or registry accessor.
  - Wrap synchronous PyTorch forward passes (`predict`, `embed_batch`, `embed_text`) in `asyncio.to_thread` to prevent blocking the asyncio event loop.
  - Add graceful fallback if GPU VRAM is tight (CPU allocation for embeddings / DeBERTa, GPU for Ollama).
- **Files Modified:**
  - `backend/app/core/model_registry.py` (New)
  - `backend/app/main.py`
  - `backend/app/api/v1/queries.py`
  - `backend/app/services/embeddings/bge_provider.py`
  - `backend/app/services/pipeline/verification_provider.py`
  - `backend/app/services/retrieval/service.py`

### Phase 3: Multi-Document Retrieval & Filtering
- **Architecture:**
  - Update `RetrievalService.search` to accept `document_ids: list[uuid.UUID] | None` (and maintain `document_id: uuid.UUID | None` for backwards compatibility).
  - Update `RAGService.generate_answer`, `ClaimVerificationService.verify_claims`, and `ClaimRepairService.process_claims` to pass the full `document_ids` list.
  - Implement candidate chunk post-filtering against the set `set(document_ids)` if provided. If empty or None, search across all documents.
- **Files Modified:**
  - `backend/app/services/retrieval/service.py`
  - `backend/app/services/pipeline/rag_service.py`
  - `backend/app/services/pipeline/claim_verification_service.py`
  - `backend/app/services/pipeline/claim_repair_service.py`

### Phase 4: Database Persistence for Queries, Claims & Repairs
- **Architecture:**
  - Implement relational models in `backend/app/models/query.py`:
    - `QueryHistory`: `id`, `question`, `mode`, `final_answer`, `created_at`.
    - `QueryDocumentLink`: Many-to-many linking queries to target documents.
    - `ClaimRecord`: `id`, `query_id`, `claim_text`, `status`, `confidence`, `repaired_text`, `is_repaired`.
    - `ClaimEvidenceLink`: Linking claims to supporting chunk IDs and source page numbers.
    - `RepairAttemptRecord`: `id`, `claim_id`, `iteration`, `candidate_text`, `nli_status`, `nli_scores`.
  - Expose query history endpoints:
    - `GET /api/v1/queries/history`: List previous queries and summaries.
    - `GET /api/v1/queries/{id}`: Detailed query, claims, and verification audit trail.
  - Generate and run Alembic migration: `add_query_and_claim_persistence`.
- **Files Modified / Created:**
  - `backend/app/models/query.py` (New)
  - `backend/app/repositories/query.py` (New)
  - `backend/app/api/v1/queries.py`
  - `backend/alembic/versions/` (New migration script)

### Phase 5: Pipeline Reliability, Bounded Repair & Scoring
- **Architecture:**
  - Maintain the 3-class NLI decision logic:
    - Entailment $\ge 0.70$ and Contradiction $< 0.70 \implies$ SUPPORTED
    - Contradiction $\ge 0.70 \implies$ CONTRADICTED
    - Else $\implies$ UNVERIFIABLE
  - Add configurable `NLI_REPAIR_ENTAILMENT_THRESHOLD = 0.60` for re-verification of rewritten propositions to improve empirical repair success without compromising safety.
  - Ensure final answer assembly strictly filters out non-supported claims while preserving excluded claims in the audit ledger.

### Phase 6: Frontend & Backend Integration
- **Architecture:**
  - Configure CORS in `backend/app/core/config.py` to allow `http://localhost:3000`, `http://127.0.0.1:3000`, `http://localhost:5173`.
  - Update `main-frontend/veridoc/lib/api-client.ts`:
    - Never silently replace failed queries with mock data in real application mode.
    - Expose an explicit "Demo Mode" toggle in the UI so users know whether they are viewing live AI output or benchmark demonstrations.
    - Connect `/claims` to load real persisted claims from `GET /api/v1/queries/history`.
    - Connect real multi-document selection in `/workspace`.
    - Connect document upload progress and real processing statuses (`extracting`, `chunking`, `embedding`, `indexing`, `ready`).
- **Files Modified:**
  - `main-frontend/veridoc/lib/api-client.ts`
  - `main-frontend/veridoc/app/workspace/page.tsx`
  - `main-frontend/veridoc/app/documents/page.tsx`
  - `main-frontend/veridoc/app/claims/page.tsx`
  - `main-frontend/veridoc/components/layout/Navbar.tsx`

### Phase 7 & 8: Reliability, Error Handling & Index Recovery
- **Architecture:**
  - Add safe index rebuild API: `POST /api/v1/retrieval/rebuild-index`.
  - When a document is deleted via `DELETE /api/v1/documents/{id}`, remove its vectors from FAISS and rebuild the ID mapping.
  - Return structured JSON error responses with clear codes (`DATABASE_UNAVAILABLE`, `LLM_UNAVAILABLE`, `INDEXING_FAILED`).

### Phase 9 & 10: Testing & Verification
- Run existing Pytest suite and add new integration tests covering:
  - Upload $\to$ chunk $\to$ embed $\to$ index $\to$ search.
  - Multi-document retrieval.
  - Query persistence and history retrieval.
  - Measure single-request latency with model singleton vs per-request reloading.

### Phase 11, 12 & 13: Documentation & Final Report
- Update `README.md`, `docs/ARCHITECTURE.md`, `docs/API_DOCUMENTATION.md`, `docs/IMPLEMENTATION_STATUS.md`.
- Author `project_audit/FINAL_IMPLEMENTATION_REPORT.md`.

---

## 3. Implementation Order

```
[Phase 1: Ingestion Pipeline & Auto-Indexing]
                 │
                 ▼
[Phase 2: AI Model Singleton & Lifespan Optimization]
                 │
                 ▼
[Phase 3: Multi-Document Retrieval & Filtering]
                 │
                 ▼
[Phase 4: Database Models & Alembic Migration for Queries/Claims]
                 │
                 ▼
[Phase 5: Pipeline Scoring, Bounded Repair & Final Assembly]
                 │
                 ▼
[Phase 6: Frontend & Backend Live Integration]
                 │
                 ▼
[Phase 7 & 8: Index Recovery, Deletion Sync & Robust Error Handling]
                 │
                 ▼
[Phase 9 & 10: Automated Tests & Latency Evaluation]
                 │
                 ▼
[Phase 11, 12 & 13: Documentation & Final Report]
```

Proceeding directly to Phase 1.
