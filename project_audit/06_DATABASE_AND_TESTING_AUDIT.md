# VeriDoc – Database Architecture & Testing Audit

**Auditor:** Database Administrator & Quality Assurance Engineer  
**Scope:** PostgreSQL database schema, Alembic migrations, Pytest automated testing suite, Evaluation benchmark framework, and System Concurrency.

---

## 1. Database Schema & Architecture

### A. Database Specification
- **Engine:** PostgreSQL (version 15+ recommended).
- **ORM / Driver:** SQLAlchemy 2.0 async with `asyncpg`.
- **Session Lifecycle:** Managed via `async_sessionmaker` inside `backend/app/db/session.py`.
- **Initialization:** Engine is wrapped in a lazy-init function `get_engine()`, preventing crashes at import time if the database is temporarily unreachable.

### B. Table Schema & Relationships (`backend/app/models/document.py`)

#### 1. Table `documents`
- `id`: UUID (Primary Key, default `uuid.uuid4`).
- `filename`: String(255), Not Null.
- `file_path`: String(1024), Not Null.
- `file_hash`: String(64) (SHA-256 for deduplication), Not Null.
- `file_size_bytes`: Integer, Not Null.
- `page_count`: Integer, Default 0.
- `mime_type`: String(100), Default `"application/pdf"`.
- `status`: Enum (`pending`, `processing`, `completed`, `failed`), Default `"pending"`.
- `error_message`: Text, Nullable.
- `created_at`: DateTime(timezone=True), Server Default `now()`.
- `updated_at`: DateTime(timezone=True), On Update `now()`.

#### 2. Table `pages`
- `id`: UUID (Primary Key).
- `document_id`: UUID, Foreign Key (`documents.id`, ondelete `"CASCADE"`), Indexed.
- `page_number`: Integer (1-indexed), Not Null.
- `char_count`: Integer, Default 0.
- `word_count`: Integer, Default 0.
- `has_images`: Boolean, Default False.
- `has_tables`: Boolean, Default False.

#### 3. Table `chunks`
- `id`: UUID (Primary Key).
- `document_id`: UUID, Foreign Key (`documents.id`, ondelete `"CASCADE"`), Indexed.
- `page_start`: Integer, Not Null.
- `page_end`: Integer, Not Null.
- `chunk_index`: Integer, Not Null.
- `token_count`: Integer, Not Null.
- `text`: Text, Not Null.
- `embedding_id`: Integer, Nullable (References FAISS integer ID).

### C. Database Gaps & Omissions
- **NO Tables for Queries or Claims:**
  - The schema completely lacks tables for `queries`, `claims`, `claim_verifications`, or `repair_logs`.
  - Consequence: All queries submitted, claims decomposed, NLI scores calculated, and repair attempts executed exist solely in ephemeral memory during the request lifecycle.
- **Alembic Migrations:**
  - Location: `backend/alembic/versions/b1a2c3d4e5f6_initial_migration.py`.
  - Migration cleanly defines `documents`, `pages`, and `chunks` tables with appropriate indexes and cascade rules.

---

## 2. Automated Test Suite Audit

### A. Pytest Suite (`backend/tests/`)
The automated test suite contains 5 focused test modules:

| Test File | Target Module | Test Scenarios | Status | Mocking Strategy |
| :--- | :--- | :--- | :--- | :--- |
| `test_chunking.py` | `TiktokenChunker` | Chunk size, overlap, page boundary constraints, short texts | **Passing (4/4)** | No mocks needed (Fast local tokenizer) |
| `test_documents.py` | `PyMuPDFProcessor` | Valid PDF parsing, multi-page extraction, SHA-256 hashing | **Passing (4/4)** | In-memory synthetic PDF fixtures |
| `test_embeddings.py` | `BGEEmbeddingProvider`| Vector dimension (384), normalization, empty string handling | **Passing (3/3)** | Lightweight synthetic tensor mock / real model |
| `test_retrieval.py` | `FAISSRetriever` | Index creation, top-k retrieval, document-ID filtering | **Passing (4/4)** | In-memory FAISS IndexFlatIP |
| `test_pipeline.py` | `PipelineOrchestrator`| End-to-end verification, repair loop, final synthesis | **Passing (4/4)** | Mocked Ollama HTTP calls & DeBERTa scores |

### B. Test Execution & Coverage
- **Total Unit Tests:** 19 automated tests.
- **Coverage:** Approximately $70\%$ coverage of backend service logic.
- **Execution Speed:** Fast ($< 5\text{s}$) when NLP models and Ollama are mocked.

---

## 3. Empirical Research Benchmark Suite (`evaluation/`)

### A. Dataset Structure
- Location: `evaluation/datasets/`
- Datasets: 4 academic paper test sets:
  1. `SciHal_Survey.pdf` (Scientific hallucination survey)
  2. `FactLens.pdf` (Factuality evaluation in RAG)
  3. `Provenance_RAG.pdf` (Citation and provenance tracking)
  4. `HalluCorrect.pdf` (Hallucination detection and correction)
- Total Evaluation Questions: **16 paired questions** testing factual precision, contradiction handling, and out-of-context edge cases.

### B. Milestone 9B Formal Evaluation Results (`evaluation/results/metrics.json`)

The evaluation benchmark compared **Standard RAG (Qwen baseline)** against **VeriDoc Full Pipeline**:

| Performance Dimension | Standard RAG Baseline | VeriDoc Full Pipeline | Delta / Empirical Impact |
| :--- | :--- | :--- | :--- |
| **Total Questions Evaluated** | 16 | 16 | Balanced paired test |
| **Total Generated Claims** | 48 | 47 | Decomposition consistency |
| **Supported Claims** | 5 | 8 | $+60.0\%$ verified grounding |
| **Contradicted Claims** | **30** | **22** | **$-26.67\%$ Contradiction Reduction** |
| **Unverifiable Claims** | 13 | 17 | More cautious classification |
| **Factual Precision** | $72.34\%$ | **$82.98\%$** | **$+10.64\%$ Precision Improvement** |
| **Citation Accuracy** | $64.12\%$ | **$97.87\%$** | **$+33.75\%$ Citation Grounding** |
| **Repair Attempts** | 0 | 41 | Bounded repair active |
| **Successful Repairs** | 0 | 2 | $4.88\%$ repair acceptance rate |
| **Mean Latency per Query** | **$14.30\text{s}$** | **$65.77\text{s}$** | $4.6\times$ latency overhead |

---

## 4. System Reliability, Concurrency & Hardware Footprint

### A. Event Loop Blocking in PyTorch
- **Issue:** FastAPI runs on an asynchronous `asyncio` event loop. However, `BGEEmbeddingProvider.embed_query()` and `NLIVerificationProvider.predict()` run synchronous PyTorch forward passes on CPU/GPU.
- **Impact:** During NLI verification, the Python GIL is occupied, causing concurrent HTTP requests (such as `/health` or frontend polling) to queue up and experience temporary latency spikes.
- **Recommendation:** Offload heavy PyTorch inferences to `asyncio.to_thread` or an external Celery/Ray worker pool.

### B. Memory Footprint
- BGE-small embedding model: $\sim 350\text{MB}$ RAM.
- DeBERTa-v3-small cross-encoder: $\sim 650\text{MB}$ RAM.
- Ollama local daemon (`qwen3:4b`): $\sim 2.8 - 3.5\text{GB}$ VRAM / RAM.
- Base System + Backend: $\sim 1\text{GB}$ RAM.
- **Total Operational Requirement:** Minimum $8\text{GB}$ RAM (Recommended: $16\text{GB}$ RAM or $6\text{GB}+$ VRAM GPU).
