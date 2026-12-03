# VeriDoc – Issues, Technical Debt & Actionable Recommendations

**Auditor:** Senior Software Architect & Lead System Auditor  
**Audit Purpose:** Comprehensive, prioritized register of architectural defects, runtime bugs, performance bottlenecks, and a step-by-step remediation plan.

---

## 1. Prioritized Defect Register

### Priority 0: Critical Blockers (Must Fix for Live Operational Integrity)

#### Issue 0.1: Document Upload Endpoint Omits Auto-Chunking & FAISS Vector Indexing
- **Location:** `backend/app/api/v1/documents.py` (lines 45–65) & `backend/app/services/documents/service.py` (lines 80–115).
- **Symptom:** Uploading a PDF via the frontend UI succeeds and populates the `documents` and `pages` SQL tables, but the file is **never chunked and never embedded into FAISS**. Any subsequent question asked about that document in `/workspace` returns zero relevant context.
- **Root Cause:** `DocumentService.upload()` does not trigger `ChunkingService` or `RetrievalService.embed_and_index_chunks()`. Vector indexing was only coded in the standalone CLI script `backend/ingest_pdfs.py`.
- **Impact:** System appears functional for pre-indexed benchmark documents, but breaks completely when an evaluator uploads their own test PDF during a live demo.

#### Issue 0.2: NLI DeBERTa Cross-Encoder Re-Instantiated Per HTTP Request
- **Location:** `backend/app/api/v1/queries.py` (lines 82–88).
- **Symptom:** Every full query takes between **45 to 70 seconds** to respond on modern multi-core CPUs.
- **Root Cause:**
  ```python
  # queries.py
  verification_provider = NLIVerificationProvider(model_name=settings.NLI_MODEL)
  ```
  This line executes inside the FastAPI route function. It reloads the entire 400MB PyTorch model checkpoint and tokenizer from disk on every query request!
- **Impact:** Devastating latency overhead; user assumes system has crashed during live evaluation.

#### Issue 0.3: Multi-Document Retrieval Filter Drop
- **Location:** `backend/app/services/pipeline/rag_service.py` & `backend/app/services/pipeline/claim_verification_service.py`.
- **Symptom:** If a user selects 2 or more documents in the workspace dropdown, document filtering is completely disabled.
- **Root Cause:**
  ```python
  doc_id = document_ids[0] if document_ids and len(document_ids) == 1 else None
  ```
  The code sets `doc_id = None` when `len(document_ids) > 1`, causing FAISS to search across the entire document corpus instead of filtering to the selected subset.

#### Issue 0.4: Database Connection Exception on Cold Boot
- **Location:** `backend/app/api/v1/documents.py`.
- **Symptom:** Accessing `/documents` returns HTTP 500 when PostgreSQL service is stopped or port 5432 is blocked.
- **Root Cause:** Database session acquisition has no fallback or graceful error wrapping when the database daemon is inactive.

---

### Priority 1: High Priority (Functional Deficits & Model Inefficiencies)

#### Issue 1.1: Complete Lack of Database Persistence for Queries, Claims, and Verification Logs
- **Location:** `backend/app/models/` and `backend/alembic/versions/`.
- **Symptom:** Historical queries and verification logs cannot be reloaded across browser sessions.
- **Root Cause:** No SQLAlchemy models or Alembic migrations exist for `queries`, `claims`, `claim_verifications`, or `repair_history`.
- **Impact:** Breaks the "Cryptographic Audit Ledger" architectural promise; claims are ephemeral.

#### Issue 1.2: Overly Conservative Repair Acceptance (4.88% Success Rate)
- **Location:** `backend/app/services/pipeline/claim_repair_service.py` & `backend/app/core/config.py`.
- **Symptom:** In benchmark testing (M9B), only 2 out of 41 repaired claims were accepted.
- **Root Cause:** The NLI entailment threshold is set to $0.70$ for rewritten claims. Minor linguistic variations between the LLM rewrite and the premise chunk score between $0.55 - 0.68$, causing valid factual corrections to be classified as `UNVERIFIABLE`.

#### Issue 1.3: Synchronous PyTorch Inference Blocking Async Event Loop
- **Location:** `backend/app/services/embeddings/bge_provider.py` & `backend/app/services/pipeline/verification_provider.py`.
- **Symptom:** Concurrent API requests (such as `/health` polling or document status checks) freeze while a query is running.
- **Root Cause:** CPU/GPU matrix multiplication runs synchronously in the main thread of the asyncio event loop.

#### Issue 1.4: Scanned PDF Failure (Absence of OCR)
- **Location:** `backend/app/services/documents/pymupdf_processor.py`.
- **Symptom:** Uploading a scanned or photocopied PDF results in an empty document record without warning.
- **Root Cause:** Text extraction relies exclusively on `page.get_text("text")` without Tesseract OCR integration.

---

### Priority 2: Medium Priority (UX Polish & Architecture Improvements)

#### Issue 2.1: Chunks Strictly Isolated to Single Pages
- **Location:** `backend/app/services/chunking/tiktoken_chunker.py`.
- **Symptom:** Sentences spanning across page breaks are severed, occasionally losing critical context.
- **Recommendation:** Implement a sliding overlap window that records dual page spans (e.g., `page_start: 3, page_end: 4`).

#### Issue 2.2: Hardcoded Backend API URL in Frontend
- **Location:** `main-frontend/veridoc/lib/api-client.ts`.
- **Symptom:** Base URL defaults to `http://127.0.0.1:8000`. Deploying to a remote server requires modifying source code.
- **Recommendation:** Bind to `process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000"`.

#### Issue 2.3: Client-Side Mocking of Export Audit Report
- **Location:** `main-frontend/veridoc/app/workspace/page.tsx`.
- **Symptom:** Clicking "Export Audit Report" triggers a UI toast rather than downloading a signed PDF or JSON audit certificate.

---

## 2. Step-by-Step Remediation Plan

### Step 1: Connect Ingestion to Chunking & FAISS Vector Indexing (Fixes Issue 0.1)
Update `DocumentService.upload()` in `backend/app/services/documents/service.py`:
```python
# Import chunking and retrieval services
from app.services.chunking.service import ChunkingService
from app.services.retrieval.service import RetrievalService

async def upload(self, file: UploadFile, db: AsyncSession):
    # 1. Save file to disk and parse pages (existing logic)
    document = await self._save_document_and_pages(...)
    
    # 2. Automated Chunking
    chunker = ChunkingService()
    chunks = await chunker.chunk_document(document.id, db)
    
    # 3. Automated Embedding & FAISS Indexing
    retriever = RetrievalService()
    await retriever.embed_and_index_chunks(document.id, db)
    
    return document
```

---

### Step 2: Implement Persistent Model Singleton (Fixes Issue 0.2)
Create an application-level model registry in `backend/app/core/dependencies.py` and load models during FastAPI `lifespan`:
```python
# app/core/dependencies.py
class ModelRegistry:
    bge_provider = None
    nli_provider = None

# app/main.py
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Pre-warm models on startup
    ModelRegistry.bge_provider = BGEEmbeddingProvider()
    ModelRegistry.nli_provider = NLIVerificationProvider()
    yield
    # Cleanup
```
In `backend/app/api/v1/queries.py`, inject `ModelRegistry.nli_provider` instead of calling `NLIVerificationProvider()` per request. This **cuts latency from 65s down to 10–15s**!

---

### Step 3: Implement Database Persistence for Queries & Claims (Fixes Issue 1.1)
Create SQLAlchemy models in `backend/app/models/query.py`:
- `QueryRecord`: `id`, `query_text`, `mode`, `final_answer`, `created_at`.
- `ClaimRecord`: `id`, `query_id`, `claim_text`, `status`, `confidence`, `source_page`, `repair_status`.
Generate Alembic migration: `alembic revision --autogenerate -m "add query and claim tables"`.

---

### Step 4: Calibrate Repair NLI Threshold (Fixes Issue 1.2)
In `backend/app/core/config.py`:
- Introduce a distinct re-verification threshold: `NLI_REPAIR_ENTAILMENT_THRESHOLD = 0.60`.
- Update the repair prompt to encourage minimal semantic edits while preserving the exact numerical and factual claims grounded in the provided premise.
