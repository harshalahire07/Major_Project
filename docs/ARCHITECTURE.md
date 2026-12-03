# System Architecture — VeriDoc

## 1. Executive Summary

**VeriDoc** is an evidence-grounded AI system designed for high-stakes document question answering, claim-level hallucination detection, and targeted evidence-grounded claim repair.

Unlike standard Retrieval-Augmented Generation (RAG) architectures that generate answers without post-hoc verification, VeriDoc treats generated text as a provisional hypothesis. It breaks answers down into atomic propositions, independently retrieves supporting or refuting context for each proposition, runs bidirectional Natural Language Inference (NLI) classification, and executes bounded, calibrated repair on contradicted or unsupported claims before finalizing the answer.

```mermaid
graph TB
    subgraph "Frontend — Next.js 15 (App Router)"
        UI["Landing Page / Workspace / Claims / Comparison / Documents / Workbench"]
        Client["Typed API Client (lib/api-client.ts)"]
        State["Session State Sync (sessionStorage + Zustand/Hooks)"]
        UI --> Client
        UI --> State
    end

    subgraph "Backend — FastAPI (Modular Monolith)"
        API["FastAPI REST Routing (app/api/v1/)"]
        Lifespan["FastAPI Lifespan Startup / Shutdown"]
        Registry["ModelRegistry Singleton Manager (app/core/model_registry.py)"]
        DocSvc["DocumentService (app/services/documents/)"]
        ChunkSvc["ChunkingService (app/services/chunking/)"]
        RetSvc["RetrievalService (app/services/retrieval/)"]
        RAG["RAGService (app/services/pipeline/rag_service.py)"]
        Decomp["ClaimDecompositionService (app/services/pipeline/)"]
        NLI["ClaimVerificationService (app/services/pipeline/)"]
        Repair["ClaimRepairService (app/services/pipeline/)"]
        Repo["QueryRepository (app/repositories/query.py)"]
    end

    subgraph "AI & ML Inference Engines"
        OLLAMA["Ollama (Qwen3-4B-Instruct-2507)"]
        BGE["SentenceTransformers (BAAI/bge-small-en-v1.5)"]
        DEBERTA["Cross-Encoder (cross-encoder/nli-deberta-v3-small)"]
    end

    subgraph "Storage & Index Layer"
        PG[("PostgreSQL (Asyncpg + SQLAlchemy ORM)")]
        FAISS_IDX[("FAISS Index (IndexFlatIP + L2 Normalization)")]
        FS[("Local File System (data/documents/)")]
    end

    Client -->|HTTP / JSON| API
    Lifespan --> Registry
    Registry --> BGE
    Registry --> FAISS_IDX
    Registry --> DEBERTA
    API --> DocSvc
    API --> RAG
    API --> Repo
    DocSvc --> ChunkSvc
    DocSvc --> RetSvc
    DocSvc --> FS
    DocSvc --> PG
    RAG --> RetSvc
    RAG --> OLLAMA
    RAG --> Decomp
    Decomp --> OLLAMA
    RAG --> NLI
    NLI --> DEBERTA
    NLI --> RetSvc
    RAG --> Repair
    Repair --> OLLAMA
    Repair --> NLI
    RAG --> Repo
    Repo --> PG
    RetSvc --> Registry
```

---

## 2. Layer Responsibilities & Module Organization

The backend follows a strict **modular monolith** architecture with clean layer separation:

| Layer | Package | Responsibility |
|---|---|---|
| **API** | `app.api.v1` | HTTP routing, request parsing, response serialization, status codes. No direct database access or heavy business logic. |
| **Core** | `app.core` | System settings (`config.py`), database session lifecycle (`database.py`), logging (`logging.py`), and AI singletons (`model_registry.py`). |
| **Schemas** | `app.schemas` & `app.api.schemas` | Pydantic v2 schemas defining domain models, API requests/responses, and internal pipeline contracts. |
| **Models** | `app.models` | SQLAlchemy 2.0 ORM entities mapping to relational tables (documents, pages, chunks, queries, answers, claims, verifications, repairs). |
| **Repositories** | `app.repositories` | Isolated database query operations with atomic transaction handling. |
| **Services** | `app.services` | Core business logic, document chunking, vector indexing, AI pipeline orchestration, claim verification, and repair algorithms. |

### Dependency Rule
```
API Layer → Services, Schemas
Services → Repositories, Schemas, Core, Model Registry
Repositories → Models, Core
Models → Core (Base)
```
No circular dependencies exist. Repositories never import Services, and Services never import HTTP handlers.

---

## 3. Core AI/ML Components & Singleton Lifecycle

### 3.1 ModelRegistry (`backend/app/core/model_registry.py`)
To prevent GPU memory leaks and redundant reloading of neural network weights across HTTP queries, all heavy AI models are managed via a thread-safe singleton registry initialized during FastAPI application lifespan:

1. **Embedding Provider (`SentenceTransformerEmbedder`)**:
   - Model: `BAAI/bge-small-en-v1.5`
   - Embedding Dimension: 384
   - Normalization: $L_2$ unit normalization applied to all chunk and query vectors.
   - Device: Automatic CUDA acceleration if available, falling back to CPU.
2. **Vector Index (`FAISSRetriever`)**:
   - Underlying Index: `faiss.IndexFlatIP` (Inner Product on normalized vectors $\equiv$ exact Cosine Similarity).
   - In-memory index with automatic persistence to `data/faiss/index.faiss` and ID-to-chunk metadata mapping in `data/faiss/metadata.json`.
3. **NLI Verification Provider (`NLIVerificationProvider`)**:
   - Model: `cross-encoder/nli-deberta-v3-small`
   - Task: Sequence-pair classification `(premise = evidence, hypothesis = claim)`.
   - Output Logits: Softmax-normalized into `[entailment, neutral, contradiction]`.
   - Singleton Caching: Class-level and registry-level caching prevents re-instantiating the Hugging Face transformer pipeline.
4. **LLM Provider (`OllamaQwenProvider`)**:
   - Model: `qwen3:4b-instruct-2507`
   - Interface: Local REST client targeting Ollama API (`/api/generate`).

---

## 4. End-to-End Pipelines

### 4.1 Document Ingestion Pipeline (`POST /api/v1/documents`)
Documents uploaded to the system undergo automatic, synchronous end-to-end processing:

```mermaid
sequenceDiagram
    autonumber
    actor Client
    participant API as Documents API
    participant DocSvc as DocumentService
    participant ChunkSvc as ChunkingService
    participant Registry as ModelRegistry
    participant FAISS as FAISSRetriever
    participant DB as PostgreSQL

    Client->>API: POST /api/v1/documents (PDF file)
    API->>DocSvc: upload(file)
    DocSvc->>DocSvc: Validate MIME & compute SHA-256
    DocSvc->>DB: Check for duplicate SHA-256 hash
    DocSvc->>DocSvc: Extract pages & text via PyMuPDF (fitz)
    DocSvc->>DB: Persist Document (status = 'chunking') & DocumentPage records
    DocSvc->>ChunkSvc: chunk_document(document, pages)
    ChunkSvc->>ChunkSvc: Generate page-boundary-respecting chunks (token-bounded)
    DocSvc->>DB: Persist DocumentChunk records (status = 'embedding')
    DocSvc->>Registry: get_embedding_provider()
    DocSvc->>Registry: get_retrieval_provider()
    DocSvc->>FAISS: add_chunks(chunks) [Compute BGE embeddings + IndexFlatIP insert]
    DocSvc->>DB: Update status to 'processed'
    DocSvc-->>API: DocumentSummary response
    API-->>Client: 201 Created (document ready for search)
```

**Index Maintenance:**
- **Document Deletion (`DELETE /api/v1/documents/{id}`)**: Automatically calls `FAISSRetriever.remove_chunks_by_ids()` to prune vector index slots and synchronize storage.
- **Index Rebuild (`POST /api/v1/documents/rebuild-index`)**: Reads all persisted database chunks and rebuilds the FAISS vector index from scratch in the event of index corruption or disk migration.

---

### 4.2 Query, Verification & Repair Pipeline (`POST /api/v1/queries`)

```mermaid
sequenceDiagram
    autonumber
    actor Client
    participant API as Queries API
    participant RAG as RAGService
    participant Ret as RetrievalService
    participant LLM as OllamaQwenProvider
    participant Decomp as ClaimDecompositionService
    participant NLI as ClaimVerificationService
    participant Repair as ClaimRepairService
    participant Repo as QueryRepository
    participant DB as PostgreSQL

    Client->>API: POST /api/v1/queries {question, document_ids}
    API->>RAG: generate_answer(query, document_ids)
    RAG->>Ret: search(query, top_k=5, document_ids)
    Ret-->>RAG: candidate evidence chunks (with page numbers)
    RAG->>LLM: generate_grounded_answer(query, context)
    LLM-->>RAG: draft_answer
    RAG->>Decomp: decompose(draft_answer)
    Decomp->>LLM: prompt_claim_extraction(draft_answer)
    LLM-->>Decomp: list of atomic claims
    loop For each atomic claim
        RAG->>NLI: verify_claim(claim, document_ids)
        NLI->>Ret: search(claim, top_k=3, document_ids)
        NLI->>NLI: evaluate cross-encoder DeBERTa NLI
        NLI-->>RAG: VerificationResult (supported / contradicted / unverifiable)
    end
    alt Any claim is CONTRADICTED or UNVERIFIABLE
        RAG->>Repair: repair_claims(claims, verifications, document_ids)
        Repair->>LLM: generate_repaired_claim(claim, evidence)
        Repair->>NLI: mandatory re-verification of repaired claim
        Note over Repair,NLI: Calibrated threshold: Entailment >= 0.60, Contradiction <= 0.20
        Repair-->>RAG: RepairedClaimsResult (with repair history)
    end
    RAG->>RAG: synthesize final answer with inline page citations
    RAG->>Repo: save_query_execution(...)
    Repo->>DB: Atomic transaction with savepoint isolation (Query, Answer, Claims, Verifications, Repairs)
    RAG-->>API: QueryResponse
    API-->>Client: 200 OK
```

---

## 5. Database Schema & Persistence

The relational database layer is managed with **SQLAlchemy 2.0 (asyncio)** and **Alembic migrations**:

### 5.1 Document Management Tables
- `documents`: Primary document records (`id`, `filename`, `file_hash`, `file_size`, `total_pages`, `status`, `error_message`, `created_at`, `updated_at`).
- `document_pages`: Extracted page content preserving exact 1-based PDF page numbers (`id`, `document_id`, `page_number`, `text`, `char_count`).
- `document_chunks`: Token-bounded, page-preserving text chunks (`id`, `document_id`, `page_id`, `chunk_index`, `text`, `token_count`, `page_start`, `page_end`).

### 5.2 Verification & Claim Audit Tables
- `queries`: Full audit record of user questions (`id`, `question`, `created_at`).
- `query_documents`: Many-to-many link scoping queries to specific documents (`query_id`, `document_id`).
- `answers`: Generated answers with pipeline metadata (`id`, `query_id`, `answer_text`, `generation_time_ms`, `total_claims`, `supported_claims`, `contradicted_claims`, `unverifiable_claims`, `created_at`).
- `claims`: Atomic claims decomposed from generated text (`id`, `answer_id`, `claim_text`, `status`, `repaired_text`, `created_at`).
- `claim_verifications`: NLI classification results per claim (`id`, `claim_id`, `status`, `confidence`, `entailment_score`, `neutral_score`, `contradiction_score`, `created_at`).
- `claim_evidence`: Supporting or refuting passages linked to verifications (`id`, `verification_id`, `chunk_id`, `document_id`, `similarity_score`, `page_number`, `passage_text`).
- `repair_attempts`: Audit log of all repair passes (`id`, `claim_id`, `iteration`, `original_claim`, `repaired_claim`, `repair_status`, `created_at`).

---

## 6. Frontend Architecture (`main-frontend/veridoc`)

The user interface is built on **Next.js 15 (App Router)** and **React 19**:

- **App Router Pages**:
  - `/` — High-impact landing page showcasing the VeriDoc value proposition, synthesis canvas, and interactive architecture.
  - `/workspace` — Primary document Q&A canvas with evidence inspector, inline page citations, and real-time claim badges.
  - `/claims` — Dedicated claim verification breakdown showing atomic propositions, NLI probabilities, and repair history.
  - `/documents` — Document repository with live ingestion statuses (`extracting`, `chunking`, `embedding`, `processed`, `failed`), upload modal, deletion, and index rebuilding.
  - `/comparison` — Side-by-side standard RAG vs. VeriDoc verified synthesis comparison.
  - `/evaluation` — Benchmark evaluation results (FaithDial, FactCC, HaluEval).
  - `/settings` — Model configurations, temperature controls, and system parameters.
- **Real vs. Demo Mode**:
  - Global toggle in the navigation sidebar allows transparent switching between live backend inference and demo simulation.
  - Real mode connects directly to the FastAPI endpoints (`/api/v1/queries`, `/api/v1/documents`, etc.) and displays actionable server error messages upon failure.
- **Session Synchronization**:
  - Verified claims generated in the workspace are automatically mirrored to browser `sessionStorage`, allowing instant cross-view exploration in the Claims Audit Inspector.
