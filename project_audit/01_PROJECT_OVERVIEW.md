# VeriDoc – Project Overview & Architectural Inventory

**Project Title:** VeriDoc – An Evidence-Grounded AI System for Document Question Answering, Hallucination Detection & Claim-Level Repair  
**Audit Date:** November 2026  
**Auditor:** Senior Software Architect, AI/ML Engineer, and System Auditor  
**Audit Mode:** Analysis-Only (Zero Code Modifications)  
**Repository Branch:** `main` (Commit `c27b602`)

---

## 1. System Identity & Thesis Concept

VeriDoc is a specialized, claim-level verifiable Retrieval-Augmented Generation (RAG) system engineered to eliminate factual hallucinations in AI-generated responses from technical and scientific documents.

Unlike conventional RAG architectures that treat retrieved context and LLM generation as an opaque, unvalidated generation pipeline, VeriDoc implements a **formal verification barrier**:
1. **Document Ingestion & Provenance:** Documents (PDFs) are ingested with strict page-level tracking.
2. **Dense Vector Retrieval:** Relevant context is retrieved using FAISS and high-density sentence embeddings (`bge-small-en-v1.5`).
3. **Draft Answer Generation:** An instruction-tuned local LLM (Qwen) generates an initial synthesis grounded in retrieved context.
4. **Atomic Claim Decomposition:** The draft response is broken down into atomic, self-contained factual propositions.
5. **NLI Verification Engine:** Every atomic proposition is cross-checked against retrieved source premises using a Natural Language Inference cross-encoder (`cross-encoder/nli-deberta-v3-small`), classifying each claim into **SUPPORTED**, **CONTRADICTED**, or **UNVERIFIABLE**.
6. **Iterative Claim Repair Loop:** Contradicted or unverifiable claims undergo a bounded repair cycle with expanded evidence and mandatory re-verification.
7. **Certified Answer Synthesis:** The final answer presented to the user is composed solely of verified factual claims accompanied by explicit page citations, while flagged or unverified propositions are transparently displayed in a dedicated audit ledger.

---

## 2. Technology Stack & Verification Matrix

| Layer | Declared Specification | Implemented In Codebase | Verified Source Path | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Frontend Framework** | Next.js 15 App Router | Next.js 15.1.3 (Turbopack, App Router) | `main-frontend/veridoc/package.json` | **Verified** |
| **Frontend UI/Styling** | React 19, Tailwind CSS, Lucide | React 19.0.0, Tailwind 3.4.1, Lucide React | `main-frontend/veridoc/package.json` | **Verified** |
| **Backend Framework** | FastAPI (Python 3.11+) | FastAPI 0.109.0, Pydantic v2.6.0, Uvicorn | `backend/requirements.txt`, `backend/app/main.py` | **Verified** |
| **Database ORM & Driver** | SQLAlchemy Async, asyncpg | SQLAlchemy 2.0.25, asyncpg 0.29.0 | `backend/app/db/session.py`, `backend/app/models/` | **Verified** |
| **Database Migrations** | Alembic | Alembic 1.13.1 | `backend/alembic/versions/` | **Verified** |
| **Local LLM Engine** | Ollama | Ollama HTTP API (`qwen3:4b-instruct` / `qwen2.5:3b`) | `backend/app/services/llm/ollama_provider.py` | **Verified** |
| **Embedding Model** | BAAI/bge-small-en-v1.5 | Hugging Face Transformers / PyTorch (384-dim) | `backend/app/services/embeddings/bge_provider.py` | **Verified** |
| **NLI Cross-Encoder** | nli-deberta-v3-small | `cross-encoder/nli-deberta-v3-small` (AutoModelForSequenceClassification) | `backend/app/services/pipeline/verification_provider.py` | **Verified** |
| **Vector Index** | FAISS | `faiss.IndexIDMap(faiss.IndexFlatIP(384))` | `backend/app/services/retrieval/faiss_retriever.py` | **Verified** |
| **Document Processing** | PyMuPDF (fitz) | PyMuPDF 1.23.21 | `backend/app/services/documents/pymupdf_processor.py`| **Verified** |
| **Tokenization & Chunking**| Tiktoken | Tiktoken 0.5.2 (`cl100k_base`, 400 token chunk / 60 overlap) | `backend/app/services/chunking/tiktoken_chunker.py` | **Verified** |

---

## 3. Repository Directory Structure Overview

The repository root is located at `c:\Users\Shree\Desktop\Major_Project-main`. Below is the comprehensive directory map detailing active, supporting, and legacy components:

```
Major_Project-main/
├── backend/                               # Primary FastAPI Backend Application
│   ├── alembic/                           # Database Migration Management
│   │   ├── env.py                         # Alembic Async Migration Environment
│   │   ├── script.py.mako                 # Migration Template
│   │   └── versions/
│   │       └── b1a2c3d4e5f6_initial_migration.py  # DDL for documents, pages, chunks
│   ├── alembic.ini                        # Alembic Configuration
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                        # FastAPI Application Entrypoint & Lifespan
│   │   ├── api/
│   │   │   └── v1/
│   │   │       ├── __init__.py
│   │   │       ├── health.py              # Health check endpoints (/health, /health/ready)
│   │   │       ├── documents.py           # Document upload, retrieval, and deletion
│   │   │       ├── queries.py             # Query submission, RAG, claim, verify, repair
│   │   │       └── evaluation.py          # Metric reporting endpoint (/metrics)
│   │   ├── core/
│   │   │   ├── __init__.py
│   │   │   ├── config.py                  # Pydantic Settings & environment variables
│   │   │   └── logging.py                 # Structured logging configuration
│   │   ├── db/
│   │   │   ├── __init__.py
│   │   │   └── session.py                 # Async SQLAlchemy engine & session factory
│   │   ├── models/
│   │   │   ├── __init__.py
│   │   │   └── document.py                # Document, Page, and Chunk SQLAlchemy ORM models
│   │   ├── schemas/
│   │   │   ├── __init__.py
│   │   │   ├── document.py                # Document upload/response DTO schemas
│   │   │   ├── query.py                   # QueryRequest, QueryResponse, Claim DTO schemas
│   │   │   └── common.py                  # Shared pagination and response schemas
│   │   └── services/
│   │       ├── chunking/
│   │       │   ├── __init__.py
│   │       │   ├── service.py             # Chunking orchestrator
│   │       │   └── tiktoken_chunker.py    # Page-bounded token-based chunking
│   │       ├── documents/
│   │       │   ├── __init__.py
│   │       │   ├── service.py             # Document storage and page extraction
│   │       │   └── pymupdf_processor.py   # PDF text extraction via PyMuPDF
│   │       ├── embeddings/
│   │       │   ├── __init__.py
│   │       │   ├── service.py             # Embedding generator service
│   │       │   └── bge_provider.py        # BGE-small-en-v1.5 embedding provider
│   │       ├── llm/
│   │       │   ├── __init__.py
│   │       │   └── ollama_provider.py     # Asynchronous Ollama HTTP client
│   │       ├── pipeline/
│   │       │   ├── __init__.py
│   │       │   ├── rag_service.py         # Initial draft answer generation
│   │       │   ├── claim_decomposer.py    # Atomic claim extraction logic
│   │       │   ├── verification_provider.py # DeBERTa cross-encoder wrapper
│   │       │   ├── claim_verification_service.py # NLI threshold classification
│   │       │   ├── repair_provider.py     # Claim repair prompt generator
│   │       │   ├── claim_repair_service.py# Bounded repair & re-verification loop
│   │       │   └── pipeline_orchestrator.py# End-to-end multi-stage pipeline coordinator
│   │       └── retrieval/
│   │           ├── __init__.py
│   │           ├── service.py             # Retrieval coordinator & post-filtering
│   │           └── faiss_retriever.py     # FAISS IndexIDMap and vector store manager
│   ├── data/                              # Persistent storage for files and indexes
│   │   ├── documents/                     # Uploaded raw PDF files categorized by UUID
│   │   │   ├── 0a283928-8547-49f9-aa2f-dd914044ee77/ # SciHal_Survey.pdf
│   │   │   ├── 0cfeb37e-6531-4c28-98e3-0599a0d8bbec/ # Provenance_RAG.pdf
│   │   │   ├── 44b36130-1c9f-4d64-89f4-18fa2ab90fe7/ # FactLens.pdf
│   │   │   └── eb77c617-3bf7-4d94-a316-f77eec8dc015/ # HalluCorrect.pdf
│   │   └── faiss/
│   │       ├── index.faiss                # Serialized FAISS IndexFlatIP (384-dim, 153 vectors)
│   │       └── mapping.json               # Integer ID to Chunk UUID lookup map
│   ├── ingest_pdfs.py                     # Offline/Standalone document ingestion script
│   ├── requirements.txt                   # Backend Python dependencies
│   └── tests/                             # Pytest automated test suite
│       ├── conftest.py                    # Fixtures and test configurations
│       ├── test_chunking.py               # Unit tests for TiktokenChunker
│       ├── test_documents.py              # Unit tests for PyMuPDF & DocumentService
│       ├── test_embeddings.py             # Unit tests for BGE provider
│       ├── test_pipeline.py               # Integration tests for VeriDoc pipeline
│       └── test_retrieval.py              # Unit tests for FAISS indexer
├── main-frontend/veridoc/                 # ACTIVE Production Next.js 15 Frontend
│   ├── app/
│   │   ├── layout.tsx                     # Root HTML wrapper and Inter font configuration
│   │   ├── page.tsx                       # High-impact landing page (Verity AI aesthetic)
│   │   ├── workspace/page.tsx             # Interactive QA & Claim Verification Canvas
│   │   ├── documents/page.tsx             # Document library, upload, and status viewer
│   │   ├── claims/page.tsx                # Granular claim explorer & audit trail
│   │   ├── comparison/page.tsx            # Side-by-side RAG vs VeriDoc visual benchmark
│   │   ├── evaluation/page.tsx            # Empirical metrics and research evaluation graphs
│   │   ├── settings/page.tsx              # System configurations & model parameter controls
│   │   └── globals.css                    # Tailwind directives & custom CSS tokens
│   ├── components/
│   │   ├── layout/
│   │   │   ├── Navbar.tsx                 # Global top navigation bar
│   │   │   └── Sidebar.tsx                # Collapsible workspace navigation sidebar
│   │   └── ui/                            # Shared reusable UI primitives
│   ├── lib/
│   │   ├── api-client.ts                  # Axios/Fetch API client with resilient fallbacks
│   │   ├── types.ts                       # Complete TypeScript domain interfaces
│   │   └── utils.ts                       # Classnames and utility helpers
│   ├── package.json                       # Next.js dependencies & scripts
│   ├── tsconfig.json                      # TypeScript strict compiler configuration
│   └── tailwind.config.ts                 # Custom color themes and animations
├── evaluation/                            # Research Benchmark & Empirical Evaluation Suite
│   ├── datasets/                          # Ground-truth QA pairs across research papers
│   ├── results/
│   │   ├── metrics.json                   # Output metrics from 16 paired runs (M9B)
│   │   └── run_history.json               # Detailed execution traces
│   ├── run_paired_evaluation.py           # Evaluation runner comparing Standard RAG vs VeriDoc
│   └── M9B_REPORT.md                      # Milestone 9B formal academic evaluation report
├── docs/                                  # Architectural specifications & technical design
├── presentation/                          # B.Tech seminar and viva presentation slides
└── README.md                              # Repository overview and setup guide
```

---

## 4. Key Component Dependency Graph & End-to-End Dataflow

The diagram below maps the runtime dataflow and inter-module dependencies across the entire VeriDoc architecture:

```
[User Browser (Next.js App Router)]
        │
        ├── POST /api/v1/documents (Upload PDF) ──────────────────────────┐
        │                                                                 │
        └── POST /api/v1/queries (Mode: "full" / "standard")              │
                    │                                                     ▼
                    ▼                                         [DocumentService]
          [FastAPI Route: queries.py]                                     │
                    │                                          [PyMuPDFProcessor]
                    ▼                                                     │
         [PipelineOrchestrator]                               [PostgreSQL: documents, pages]
                    │                                                     │
                    ├───────► [RetrievalService]                          │
                    │                  │                                  │
                    │                  ▼                                  │
                    │         [BGEEmbeddingProvider]                      │
                    │                  │                                  │
                    │                  ▼                                  │
                    │          [FAISSRetriever]                           │
                    │          (IndexFlatIP: 384d)                        │
                    │                  │                                  │
                    │                  ▼                                  │
                    │          (Top-K Chunks)                             │
                    │                                                     │
                    ├───────► [RAGService] ◄──────────────────────────────┘
                    │                  │
                    │                  ▼
                    │         [OllamaLLMProvider] (Qwen-3 4B)
                    │                  │
                    │                  ▼
                    │         (Draft Synthesis)
                    │
                    ├───────► [ClaimDecomposer]
                    │                  │
                    │                  ▼
                    │         (Atomic Claims List)
                    │
                    ├───────► [ClaimVerificationService]
                    │                  │
                    │                  ▼
                    │       [NLIVerificationProvider]
                    │       (DeBERTa-v3-small Cross-Encoder)
                    │                  │
                    │                  ▼
                    │      [Classification Matrix]
                    │   (SUPPORTED / CONTRADICTED / UNVERIFIABLE)
                    │
                    ├───────► [ClaimRepairService] (Bounded: max 2 iters)
                    │                  │
                    │                  ▼
                    │          [RepairProvider] (LLM Prompt)
                    │                  │
                    │                  ▼
                    │      [Re-Verification by NLI]
                    │
                    └───────► [Final Answer Assembly]
                               (SUPPORTED claims + Page citations)
                                       │
                                       ▼
                       [Return QueryResponse DTO to Client]
```

---

## 5. Architectural Reality: Implementation vs. Design Intent

While the codebase exhibits strong architectural cohesion, modular separation, and sophisticated NLP pipelines, our file-by-file audit reveals five fundamental discrepancies between the theoretical design and the actual implemented code:

1. **Ingestion Pipeline Disconnect:**
   - *Design Intent:* Uploading a document via the web UI immediately extracts text, generates embeddings, and adds vectors to FAISS for immediate query retrieval.
   - *Implemented Reality:* `POST /api/v1/documents` (`backend/app/api/v1/documents.py`) saves the PDF to disk and creates `Document` and `Page` rows in PostgreSQL, but **never invokes `ChunkingService` or `RetrievalService.embed_and_index_chunks()`**. Indexing is only implemented in the standalone script `backend/ingest_pdfs.py`. Newly uploaded files are completely invisible to vector search.
2. **Transient Verification State (No Database Persistence for Queries):**
   - *Design Intent:* VeriDoc maintains an immutable audit ledger of all queries, extracted claims, NLI confidence scores, and repair iterations.
   - *Implemented Reality:* PostgreSQL only contains tables for `documents`, `pages`, and `chunks`. Queries, claims, and repair trails exist purely in-memory as Pydantic DTOs during the HTTP request lifecycle. Once the response is sent, the claims and verifications vanish from the backend.
3. **Model Re-Instantiation Overhead:**
   - *Design Intent:* NLI verification runs efficiently on local hardware.
   - *Implemented Reality:* `NLIVerificationProvider` is initialized dynamically inside the `submit_query` route on every incoming request. This forces Hugging Face Transformers to re-allocate model weights in memory on every query, inflating query latency by 45–60 seconds.
4. **Single-Document Scope Restriction:**
   - *Design Intent:* Users can query across a multi-document corpus or select multiple documents in the workspace.
   - *Implemented Reality:* The retrieval filtering logic defaults to `doc_id = None` (unfiltered search across all indexed chunks) whenever more than one document is selected, because `retrieval_service.retrieve()` only accepts a single `document_id`.
5. **Frontend Resilient Simulation Layer:**
   - *Design Intent:* The frontend visualizes live backend inference.
   - *Implemented Reality:* To guarantee high-fidelity demos even when local GPU resources, Ollama, or PostgreSQL are unavailable, `main-frontend/veridoc/lib/api-client.ts` implements an intelligent keyword-aware mock engine keyed to the four research benchmark papers (`SciHal`, `FactLens`, `Provenance`, `HalluCorrect`). When the backend returns an error or is unreachable, the UI seamlessly transitions to benchmark simulation without throwing breaking exceptions.
