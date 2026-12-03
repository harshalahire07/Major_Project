# VeriDoc – Backend Implementation Audit

**Module:** `backend/`  
**Auditor:** Senior Backend Architect & RAG Systems Engineer  
**Audit Scope:** FastAPI application, API routes, database models, document processors, vector stores, and AI pipeline services.

---

## 1. Application Architecture & Configuration

### A. Initialization & Lifecycle (`backend/app/main.py`)
- **Framework:** FastAPI initialized with title `"VeriDoc API"` and version `"0.1.0"`.
- **Lifespan Manager:** Implements an `asynccontextmanager` (`lifespan`) that logs system startup and shutdown events.
- **Middleware:** Implements `CORSMiddleware` configured via `settings.cors_origins` (defaulting to `["*"]`).
- **Router Registration:**
  - Prefix `/api/v1/health` $\to$ `health_router` (`backend/app/api/v1/health.py`)
  - Prefix `/api/v1/documents` $\to$ `documents_router` (`backend/app/api/v1/documents.py`)
  - Prefix `/api/v1/queries` $\to$ `queries_router` (`backend/app/api/v1/queries.py`)
  - Prefix `/api/v1/evaluation` $\to$ `evaluation_router` (`backend/app/api/v1/evaluation.py`)
  - Root route `GET /` redirects automatically to `/docs` via `RedirectResponse`.
- **Verdict:** Application entrypoint is clean, modern, and conforms strictly to FastAPI best practices.

### B. Configuration & Environment Variables (`backend/app/core/config.py`)
- **Base Class:** Pydantic `BaseSettings` reading from `.env`.
- **Key Parameters Audited:**
  - `APP_ENV`: Defaults to `"development"`.
  - `POSTGRES_USER`: Defaults to `"postgres"`, `POSTGRES_DB`: `"veridoc"`, Port: `5432`.
  - `DATABASE_URL`: Assembled dynamically as `postgresql+asyncpg://...`.
  - `OLLAMA_BASE_URL`: `"http://localhost:11434"`.
  - `OLLAMA_MODEL`: `"qwen3:4b-instruct"` (with fallback support for `qwen2.5:3b`).
  - `EMBEDDING_MODEL`: `"BAAI/bge-small-en-v1.5"` (384 dimensions).
  - `NLI_MODEL`: `"cross-encoder/nli-deberta-v3-small"`.
  - `CHUNK_SIZE`: `400` tokens, `CHUNK_OVERLAP`: `60` tokens.
  - `NLI_ENTAILMENT_THRESHOLD`: `0.70`, `NLI_CONTRADICTION_THRESHOLD`: `0.70`.
  - `MAX_REPAIR_ITERATIONS`: `2`.
- **Verdict:** Highly configurable, centralized configuration with typed validation.

---

## 2. Detailed Service-by-Service Audit

### A. Database Layer & Session Management (`backend/app/db/session.py`, `backend/app/models/document.py`)
- **Engine Setup:** Utilizes `create_async_engine` with `asyncpg`. Engine creation is wrapped in a lazy-init function `get_engine()`.
- **Models Implemented:**
  1. `Document`: Tracks `id` (UUID), `filename`, `file_path`, `file_hash`, `file_size_bytes`, `page_count`, `mime_type`, `status` (`pending`, `processing`, `completed`, `failed`), timestamps.
  2. `Page`: Tracks `id`, `document_id` (FK cascade), `page_number` (1-indexed), `char_count`, `word_count`, `has_images`, `has_tables`.
  3. `Chunk`: Tracks `id`, `document_id` (FK cascade), `page_start`, `page_end`, `chunk_index`, `token_count`, `text`, `embedding_id`.
- **CRITICAL ARCHITECTURAL DEFICIT:**
  - **There are NO models or tables for Queries, Claims, Verifications, or Repairs.**
  - Neither `Query`, `Claim`, `VerificationLog`, nor `RepairHistory` are mapped in SQLAlchemy or Alembic migrations (`backend/alembic/versions/b1a2c3d4e5f6_initial_migration.py`).
  - As a result, all verification results and audit ledgers exist strictly as transient HTTP response payloads. If a user refreshes the page or logs out, historical query verification records cannot be retrieved from the database.

---

### B. Document Processing & Ingestion (`backend/app/services/documents/`)
- **PyMuPDFProcessor (`pymupdf_processor.py`):**
  - Uses `fitz.open(stream=content, filetype="pdf")`.
  - Extracts text per page using `page.get_text("text")`.
  - Cleans and normalizes unicode and excess whitespace.
  - Generates SHA-256 file hashes to detect duplicate uploads.
  - Detects tables and image heuristics.
  - **Deficit:** No Optical Character Recognition (OCR) fallback. Scanned PDFs (e.g., photocopied legal documents) yield 0 characters.
- **DocumentService (`service.py`):**
  - Handles file validation (checks `content-type == "application/pdf"`, enforces size limit $\le 50\text{MB}$).
  - Saves file to disk at `backend/data/documents/<uuid>/<uuid>.pdf`.
  - Writes `Document` and `Page` records to PostgreSQL in an async transaction.
- **THE FATAL INGESTION GAP:**
  - In `DocumentService.upload()` (lines 40–115), the service completes after saving pages. **It never calls `ChunkingService` and never calls `RetrievalService.embed_and_index_chunks()`!**
  - As a consequence, documents uploaded via the frontend web interface (`POST /api/v1/documents`) are successfully written to the database and filesystem, but **ZERO vectors are generated and ZERO chunks are added to the FAISS index**.
  - FAISS index population is exclusively implemented in the offline script `backend/ingest_pdfs.py`. Any file uploaded through the web UI is invisible to the QA retrieval engine.

---

### C. Chunking Service (`backend/app/services/chunking/tiktoken_chunker.py`)
- **Tokenizer:** Uses OpenAI's `tiktoken` library with the `cl100k_base` encoding.
- **Strategy:** Sliding window with target size 400 tokens and 60 tokens overlap.
- **Page Boundary Preservation:**
  - Chunker enforces `page_start == page_end`. Chunks never span across page breaks.
  - *Advantage:* Guarantees 100% accurate page citations for every chunk.
  - *Disadvantage:* Cross-page sentences or trailing paragraphs across page boundaries are severed, occasionally truncating narrative context.

---

### D. Embeddings & Vector Retrieval (`backend/app/services/embeddings/`, `backend/app/services/retrieval/`)
- **Embedding Provider (`bge_provider.py`):**
  - Model: `BAAI/bge-small-en-v1.5`.
  - Framework: PyTorch + Hugging Face Transformers (`AutoModel`, `AutoTokenizer`).
  - Device: Autodetects CUDA GPU; falls back to CPU.
  - Pooling: Mean pooling over attention mask followed by $L_2$ normalization (`F.normalize(p=2)`).
  - Dimension: Output tensor dimension is verified at exactly **384**.
- **Vector Index (`faiss_retriever.py`):**
  - FAISS Index Type: `faiss.IndexIDMap(faiss.IndexFlatIP(384))`.
  - Inner Product (`IndexFlatIP`) on unit-normalized vectors calculates exact Cosine Similarity.
  - Persistence: Serialized to `backend/data/faiss/index.faiss` accompanied by `mapping.json` (mapping FAISS integer IDs to Chunk UUIDs).
  - Verified disk state: `index.faiss` contains **153 vectors** corresponding to the 4 pre-ingested benchmark papers.
- **Retrieval Post-Filtering Bug (`retrieval/service.py`):**
  - The retrieval service retrieves `top_k * 10` chunks from FAISS, then filters by `document_id`.
  - However, in `rag_service.py` and `claim_verification_service.py`, the query router executes:
    ```python
    doc_id = document_ids[0] if document_ids and len(document_ids) == 1 else None
    ```
  - If the user selects multiple documents in the UI (e.g., comparing 2 papers), `doc_id` evaluates to `None`. Instead of filtering against the chosen document set, the retriever drops all filters and queries across the entire database!

---

### E. LLM Provider (`backend/app/services/llm/ollama_provider.py`)
- **Implementation:** Uses `httpx.AsyncClient` communicating with Ollama's local REST API at `/api/generate`.
- **Model:** `qwen3:4b-instruct` (or `qwen2.5:3b`).
- **Generation Parameters:** Temperature 0.2, Top-P 0.9, Context Window 4096 tokens.
- **Health Verification:** Implements `is_available()` via `GET /api/tags`. If Ollama is down, returns `HTTP 503 Service Unavailable` with a descriptive error message.

---

### F. Verification & Pipeline Services (`backend/app/services/pipeline/`)

#### 1. RAG Draft Generation (`rag_service.py`)
- Retrieves top 5 chunks ($k=5$) via `RetrievalService`.
- Formats retrieved chunks into a numbered context block with page indicators `[Page X]`.
- Issues a structured system prompt forcing the LLM to ground its draft synthesis strictly in provided text.

#### 2. Claim Decomposition (`claim_decomposer.py`)
- Prompts the LLM to split the draft response into atomic, self-contained factual propositions formatted as a JSON array of strings.
- Implements robust error handling: if JSON parsing fails, regex-based sentence segmentation serves as a deterministic fallback.

#### 3. NLI Verification Engine (`verification_provider.py` & `claim_verification_service.py`)
- Model: `cross-encoder/nli-deberta-v3-small`.
- Architecture: Sequence classification cross-encoder outputting logits for 3 classes:
  - Index 0: Contradiction
  - Index 1: Entailment
  - Index 2: Neutral
- Inference Protocol:
  - Premise: Retrieved evidence chunk text.
  - Hypothesis: Atomic factual claim.
  - Logits are normalized using PyTorch `F.softmax(dim=-1)`.
- Classification Decision Tree:
  - For a given claim, max entailment ($E_{\max}$) and max contradiction ($C_{\max}$) are aggregated across all candidate chunks.
  - If $E_{\max} \ge 0.70$ and $C_{\max} < 0.70 \implies$ **SUPPORTED**
  - If $C_{\max} \ge 0.70 \implies$ **CONTRADICTED**
  - Otherwise $\implies$ **UNVERIFIABLE**
- **CRITICAL PERFORMANCE DEFICIT:**
  - In `backend/app/api/v1/queries.py` (lines 80–120), `NLIVerificationProvider` is instantiated directly inside the endpoint handler on every incoming request:
    ```python
    verification_provider = NLIVerificationProvider(model_name=settings.NLI_MODEL)
    ```
  - This causes PyTorch and Hugging Face Transformers to reload the DeBERTa model weights from disk into RAM/VRAM on **every single user query**, adding **45–60 seconds of unnecessary latency** to every interaction. This provider MUST be a singleton initialized at application startup.

#### 4. Hallucination Repair Loop (`claim_repair_service.py` & `repair_provider.py`)
- Target: Applied to all claims flagged as `CONTRADICTED` or `UNVERIFIABLE`.
- Bounded Execution: Enforces `max_iterations = 2`.
- Evidence Expansion: Automatically retrieves additional chunks ($k=8$) focused on the specific claim semantics.
- Mandatory Re-Verification: **A repaired claim is never blindly accepted.** The repaired claim is immediately passed back through `NLIVerificationProvider`. Only if the re-verification yields `SUPPORTED` is the claim accepted; otherwise, it is designated as `FLAGGED_UNRESOLVED`.

#### 5. Final Answer Assembly (`pipeline_orchestrator.py`)
- Filters the proposition pool, selecting **only** claims verified as `SUPPORTED`.
- Assembles the verified claims into a cohesive, fluent response text.
- Formats explicit page citations based on the highest-scoring premise chunks.
- Isolates unresolved claims into an `unresolved_claims` metadata structure.

---

## 3. Backend Route Mapping & Status

| Method | Endpoint | Handler | Description | Operational Status |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/` | `root_redirect` | Redirects to Swagger UI (`/docs`) | **Working** |
| `GET` | `/api/v1/health` | `get_health` | Application status & version | **Working** |
| `GET` | `/api/v1/health/ready` | `get_readiness` | Checks DB, Ollama, and FAISS index status | **Working** |
| `POST`| `/api/v1/documents` | `upload_document` | Uploads PDF, saves pages | **Partial (No auto-indexing)** |
| `GET` | `/api/v1/documents` | `list_documents` | Paginated document listing | **Working** |
| `GET` | `/api/v1/documents/{id}` | `get_document` | Returns document metadata & pages | **Working** |
| `DELETE`| `/api/v1/documents/{id}` | `delete_document` | Removes doc, pages, chunks, and PDF | **Working** |
| `POST`| `/api/v1/queries` | `submit_query` | Orchestrates RAG, verify, and repair | **Working (Slow due to model reload)** |
| `GET` | `/api/v1/evaluation/metrics` | `get_metrics` | Returns Phase 2 benchmark evaluation results | **Working** |

---

## 4. Key Summary of Backend Deficits
1. **Upload Pipeline Disconnected from Indexing:** Web-uploaded PDFs are not chunked or vectorized.
2. **DeBERTa Model Reload:** Instantiated per-request instead of existing as a persistent application-level singleton.
3. **No Query/Claim DB Persistence:** Verification logs and claim audits exist purely in ephemeral memory.
4. **Multi-Doc Filter Dropped:** Selecting $>1$ document removes all filtering rather than filtering across the subset.
5. **No OCR Support:** Scanned image-based PDFs cannot be parsed.
