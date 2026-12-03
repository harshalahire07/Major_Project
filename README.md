# VeriDoc: An Evidence-Grounded AI System for Document Question Answering, Hallucination Detection & Claim-Level Repair

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.13-blue.svg" alt="Python 3.13" />
  <img src="https://img.shields.io/badge/FastAPI-0.115-009688.svg" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Next.js-15.5-black.svg" alt="Next.js 15" />
  <img src="https://img.shields.io/badge/React-19.0-61DAFB.svg" alt="React 19" />
  <img src="https://img.shields.io/badge/FAISS-CPU-green.svg" alt="FAISS" />
  <img src="https://img.shields.io/badge/PyTorch-DeBERTa--v3-red.svg" alt="DeBERTa-v3" />
  <img src="https://img.shields.io/badge/Tests-120%20Passed-success.svg" alt="Tests" />
</p>

---

## 1. Overview & Problem Statement

Conventional Retrieval-Augmented Generation (RAG) applications query document chunks and pass them into Large Language Models (LLMs) to formulate answers. However, modern LLMs frequently produce **hallucinations**—statements that sound fluent and authoritative but contradict the provided source or make unverifiable assertions.

**VeriDoc** solves this by introducing a **post-generation verification and claim-level repair layer**:
1. It decomposes LLM-generated answers into **atomic claims**.
2. It independently retrieves source passages for each individual claim.
3. It runs a dedicated **Cross-Encoder NLI model (`cross-encoder/nli-deberta-v3-small`)** to classify each claim as `SUPPORTED`, `CONTRADICTED`, or `UNVERIFIABLE`.
4. Contradicted or unverifiable claims undergo **bounded, evidence-grounded repair**, generating corrected propositions that are strictly re-verified before being accepted into the final answer.
5. All verification evidence, NLI probabilities, source page citations, and repair logs are fully audited and surfaced to the user.

---

## 2. Key Features

- **Automated Document Ingestion**: Upload multi-page PDFs with instantaneous page-level text extraction (PyMuPDF), token-bounded chunking preserving exact page numbers, unit-$L_2$-normalized BGE embeddings, and FAISS indexing.
- **ModelRegistry Singleton Lifecycle**: Pre-warms embedding (`BAAI/bge-small-en-v1.5`) and NLI (`cross-encoder/nli-deberta-v3-small`) models during FastAPI startup to ensure zero-overhead inference on subsequent requests.
- **Multi-Document Retrieval Scoping**: Retrieve from single or multi-document selections with 10x over-fetching and strict document ID post-filtering.
- **Calibrated Claim Repair**: Dual-phase repair strategy enforcing calibrated entailment thresholds ($E \ge 0.60, C \le 0.20, E > N$) with mandatory NLI re-verification.
- **Comprehensive Database Auditing**: Full relational persistence for queries, answers, atomic claims, NLI scores, evidence passages, and repair attempts using PostgreSQL and SQLAlchemy asyncpg with savepoint isolation.
- **Index Recovery & Maintenance**: Real-time vector removal upon document deletion and a dedicated `POST /api/v1/documents/rebuild-index` endpoint to reconstruct FAISS indices on demand.
- **Enterprise-Grade UI**: Next.js 15 App Router frontend featuring real-time ingestion status indicators, claim auditing canvas, side-by-side RAG comparison, and a switchable Real vs. Demo mode.

---

## 3. Technology Stack

| Layer | Component | Description |
|---|---|---|
| **Frontend** | Next.js 15.5, React 19, TypeScript, Tailwind CSS | Active web frontend located in `main-frontend/veridoc/` |
| **Backend API** | FastAPI, Pydantic v2, Uvicorn | High-performance asynchronous REST API located in `backend/` |
| **Database** | PostgreSQL 16, asyncpg, SQLAlchemy 2.0, Alembic | Async relational persistence with complete migration history |
| **Vector Engine** | FAISS (`faiss-cpu`), `IndexFlatIP` | Exact Cosine Similarity search over unit-normalized 384-d vectors |
| **Text Embeddings** | `BAAI/bge-small-en-v1.5` | High-accuracy dense semantic text embeddings (Hugging Face) |
| **NLI Verification** | `cross-encoder/nli-deberta-v3-small` | Sequence-pair cross-encoder classifying entailment/contradiction |
| **Generation LLM** | Ollama, Qwen3-4B-Instruct-2507 | Local generative model for initial answer draft & claim repair |
| **Document Engine** | PyMuPDF (`fitz`), Tiktoken | High-fidelity PDF extraction preserving exact page boundaries |

---

## 4. Repository Structure

```
Major_Project-main/
├── backend/                         # FastAPI Modular Monolith Backend
│   ├── alembic/                     # Database migrations (including query/claim persistence)
│   ├── app/
│   │   ├── api/v1/                  # REST endpoints (/documents, /queries, /health)
│   │   ├── core/                    # Config, database, logging, model_registry.py
│   │   ├── models/                  # SQLAlchemy ORM models (document, page, chunk, query)
│   │   ├── repositories/            # Data access layer (document.py, query.py)
│   │   ├── schemas/                 # Pydantic v2 request/response schemas
│   │   └── services/                # Business logic (documents, chunking, retrieval, pipeline)
│   ├── tests/                       # 121 automated unit and integration tests
│   ├── pyproject.toml               # Poetry/pip configuration
│   └── requirements.txt             # Python dependencies
├── main-frontend/veridoc/           # Active Next.js 15 Web Application
│   ├── app/                         # App Router pages (/, /workspace, /claims, /documents, etc.)
│   ├── components/                  # React UI components (workspace, claims, documents, layout)
│   ├── lib/                         # Typed API client, demo simulation, utilities
│   ├── types/                       # TypeScript data contracts
│   └── package.json                 # Next.js & React dependencies
├── docs/                            # Project Documentation
│   ├── ARCHITECTURE.md              # Detailed system architecture & sequence diagrams
│   ├── API_DOCUMENTATION.md         # Comprehensive REST API reference
│   ├── IMPLEMENTATION_STATUS.md     # Detailed phase-by-phase completion report
│   └── TEST_REPORT.md               # Automated testing & verification report
├── project_audit/                   # Comprehensive Project Audit & Implementation Reports
│   ├── 01_REPOSITORY_OVERVIEW.md    # Initial repository discovery audit
│   ├── 11_IMPLEMENTATION_PLAN.md    # Technical execution & stabilization plan
│   └── FINAL_IMPLEMENTATION_REPORT.md # Final executive audit & completion verification
└── README.md                        # Master project guide (this file)
```

---

## 5. Getting Started & Local Development

### 5.1 Prerequisites
- **Python**: 3.12 or 3.13
- **Node.js**: v18.0.0 or higher (v20+ recommended)
- **PostgreSQL**: Running locally or via Docker
- **Ollama**: Installed and running locally

### 5.2 Step 1: AI Model Preparation (Ollama)
Pull the generation model using Ollama:
```bash
ollama pull qwen3:4b-instruct-2507
# Or if using standard Qwen:
ollama run qwen2.5:3b
```

### 5.3 Step 2: Backend Setup
1. Navigate to the backend directory and set up a virtual environment:
   ```bash
   cd backend
   python -m venv venv
   # On Windows:
   venv\Scripts\activate
   # On Linux/macOS:
   source venv/bin/activate
   ```
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Configure environment variables in `.env` (or copy from `.env.example`):
   ```ini
   DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/veridoc
   OLLAMA_BASE_URL=http://localhost:11434
   OLLAMA_MODEL=qwen3:4b-instruct-2507
   EMBEDDING_MODEL_NAME=BAAI/bge-small-en-v1.5
   NLI_MODEL_NAME=cross-encoder/nli-deberta-v3-small
   FAISS_INDEX_PATH=data/faiss/index.faiss
   DOCUMENTS_STORAGE_PATH=data/documents
   ```
4. Run database migrations:
   ```bash
   alembic upgrade head
   ```
5. Start the FastAPI development server:
   ```bash
   uvicorn app.main:app --reload --port 8000
   ```
   The backend API will be live at `http://localhost:8000` (Swagger docs at `http://localhost:8000/docs`).

### 5.4 Step 3: Frontend Setup
1. Navigate to the active frontend directory:
   ```bash
   cd main-frontend/veridoc
   ```
2. Install Node dependencies:
   ```bash
   npm install
   ```
3. Start the Next.js development server:
   ```bash
   npm run dev
   ```
   The web application will be accessible at `http://localhost:3000`.

---

## 6. Testing & Quality Assurance

The codebase includes an extensive automated test suite covering all services, APIs, and AI integrations:

```bash
# Run backend test suite (121 tests)
pytest backend/tests

# Run frontend type-check & production build
cd main-frontend/veridoc
npm run build
```

**Verification Results:**
- **Backend Tests**: 120 Passed, 1 Skipped (100% success rate across API, chunking, retrieval, claim decomposition, verification, repair, and database persistence).
- **Frontend Build**: Zero TypeScript errors, zero linting errors, 11/11 static and dynamic routes compiled cleanly.

---

## 7. Key REST API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/v1/documents` | Upload a PDF document (extracts, chunks, embeds, and indexes into FAISS) |
| `GET` | `/api/v1/documents` | List all processed documents with chunk and page counts |
| `DELETE` | `/api/v1/documents/{id}` | Delete a document and prune its chunk vectors from the FAISS index |
| `POST` | `/api/v1/documents/rebuild-index` | Reconstruct the FAISS vector index from all active database chunks |
| `POST` | `/api/v1/queries` | Execute RAG question answering, claim-level NLI verification, and repair |
| `GET` | `/api/v1/queries/history` | Retrieve historical queries, answers, claims, and repair records |
| `GET` | `/api/v1/health` | System health check (database, Ollama, and vector index status) |

For complete request/response schemas and examples, refer to [docs/API_DOCUMENTATION.md](file:///c:/Users/Shree/Desktop/Major_Project-main/docs/API_DOCUMENTATION.md).

---

## 8. Authors & Project Attribution

**VeriDoc** was developed as a Final-Year B.Tech Major Project in Computer Science & Engineering.
- **Architect & Developer**: Project Team
- **Project Domain**: Evidence-Grounded AI, Natural Language Inference, Hallucination Repair, RAG Systems
