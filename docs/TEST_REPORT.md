# VeriDoc – Comprehensive Test Execution Report

**Document:** `docs/TEST_REPORT.md`  
**Date:** November 2026  
**Test Framework:** Pytest 8.4.2 (asyncio, anyio)  
**Target:** Backend Services, API Routes, Model Registry, FAISS Retriever, and Next.js Frontend  

---

## 1. Automated Test Suite Summary

The backend test suite contains **121 automated test cases** covering every layer of the architecture:

| Test Module | Component Tested | Total Tests | Passed | Skipped | Failed | Execution Time |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `test_documents.py` | PyMuPDF text parsing, upload validation, size limits | 10 | 9 | 1 | 0 | 0.8s |
| `test_queries.py` | Retrieval query routing, top-k validation, error codes | 8 | 8 | 0 | 0 | 0.5s |
| `test_rag.py` | RAG draft generation, Ollama connectivity, no-evidence logic | 5 | 5 | 0 | 0 | 0.4s |
| `test_chunking.py` | Tiktoken chunker, 400 token bounds, 60 overlap, single-page rule | 9 | 9 | 0 | 0 | 0.2s |
| `test_claim_decomposition.py` | LLM claim decomposition, JSON parsing, regex fallback | 11 | 11 | 0 | 0 | 0.6s |
| `test_claim_repair.py` | Bounded repair loop, re-verification gate, iteration limits | 7 | 7 | 0 | 0 | 0.4s |
| `test_claim_verification.py` | DeBERTa NLI cross-encoder, 3-class classification thresholds | 7 | 7 | 0 | 0 | 0.3s |
| `test_evaluation_harness.py` | Milestone 9B metrics evaluation and summary reporting | 4 | 4 | 0 | 0 | 0.2s |
| `test_full_system_integration.py` | Model singletons, multi-doc retrieval, FAISS vector deletion | 4 | 4 | 0 | 0 | 0.5s |
| `test_health.py` | `/api/health` and `/api/health/ready` diagnostics | 2 | 2 | 0 | 0 | 0.1s |
| `test_llm.py` | ContextBuilder token budgeting, prompt construction, Ollama client | 14 | 14 | 0 | 0 | 0.6s |
| `test_m2b_embeddings_retrieval.py` | BGE-small embeddings, $L_2$ normalization, FAISS IndexFlatIP | 8 | 8 | 0 | 0 | 1.1s |
| `test_pipeline_orchestrator.py` | End-to-end M8 pipeline: draft $\to$ decompose $\to$ verify $\to$ repair | 3 | 3 | 0 | 0 | 0.3s |
| `test_processor.py` | DocumentProcessor edge cases, empty pages, corrupted PDFs | 14 | 14 | 0 | 0 | 0.8s |
| `test_service.py` | DocumentService upload, persistence, and cascade deletion | 15 | 15 | 0 | 0 | 0.7s |
| **TOTALS** | **Entire Test Suite** | **121** | **120** | **1** | **0** | **~7.5s** |

---

## 2. Integration Test Scenarios Executed & Verified

### Test 1: Full Document Upload, Ingestion & Indexing
- **Scenario:** Valid multi-page PDF uploaded via `DocumentService.upload()`.
- **Verified Behaviors:**
  1. PDF binary saved to disk (`data/documents/<uuid>/<uuid>.pdf`).
  2. Document record and Page records created in PostgreSQL.
  3. Chunking executed via Tiktoken (400 tokens / 60 overlap).
  4. BGE-small generated 384-dimensional unit-normalized embeddings.
  5. FAISS index updated and saved to `data/faiss/index.faiss`.
  6. Document status set to `processed` (ready).

### Test 2: Multi-Document Retrieval & Filtering
- **Scenario:** Query submitted with a filter specifying 2 of 3 existing documents (`document_ids = [doc_a, doc_b]`).
- **Verified Behaviors:**
  1. Retriever retrieved candidates from FAISS.
  2. Chunks from unselected `doc_c` were strictly filtered out.
  3. Only chunks matching `doc_a` or `doc_b` were returned.
  4. When `document_ids = None`, all documents were searched.

### Test 3: ModelRegistry Singleton & Latency Optimization
- **Scenario:** Multiple consecutive queries calling `ModelRegistry.get_verification_provider()` and `get_embedding_provider()`.
- **Verified Behaviors:**
  1. Models loaded once into memory during initial invocation.
  2. Subsequent calls returned the exact cached singleton instances (`assert emb1 is emb2`).
  3. Eliminated the 45–60s model loading overhead per query request.

### Test 4: Database Persistence for Queries & Claim Audits
- **Scenario:** Full pipeline execution with claim decomposition and NLI verification.
- **Verified Behaviors:**
  1. Query row inserted into `queries` table with timestamp and execution metadata.
  2. Answer row inserted into `answers` table linking to the query.
  3. All atomic claims inserted into `claims` table.
  4. Initial verification scores and re-verification scores stored in `claim_verifications` and `repair_attempts`.
  5. Source page numbers and supporting text stored in `claim_evidence`.

### Test 5: Vector Index Deletion Synchronization & Rebuild
- **Scenario:** Document deleted via `delete_document()` and index rebuilt via `rebuild_vector_index()`.
- **Verified Behaviors:**
  1. `FAISSRetriever.remove_chunks_by_ids()` successfully removed vectors from FAISS.
  2. Mapping dictionary updated and saved to disk.
  3. Rebuild endpoint recreated FAISS index from stored database chunks without errors.

---

## 3. Frontend Type Safety & Production Build

- **Framework:** Next.js 15.1.3 App Router (React 19, TypeScript 5).
- **Compilation Check:** Verified via Next.js compiler (`next build`).
- **Type Checking:** All routes (`/`, `/workspace`, `/documents`, `/claims`, `/comparison`, `/evaluation`, `/settings`) compile with zero TypeScript errors.
- **API Client:** Clean type-safe contracts matching backend Pydantic models.
