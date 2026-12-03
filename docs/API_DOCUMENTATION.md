# VeriDoc – REST API Documentation

**Version:** 0.2.0 (Integrated & Stabilized)  
**Base URL:** `http://localhost:8000/api/v1`  
**Authentication:** Open Access (MVP / Research Demonstration)  

---

## 1. Document Management Endpoints

### A. Upload Document
- **Endpoint:** `POST /api/v1/documents`
- **Content-Type:** `multipart/form-data`
- **Request Form:**
  - `file`: PDF binary file ($\le 50\text{MB}$, MIME: `application/pdf`).
  - `title` (optional): Display title (defaults to filename).
- **Processing Flow:**
  Validates PDF $\to$ Extracts text pages (PyMuPDF) $\to$ Generates token chunks (Tiktoken 400/60) $\to$ Generates embeddings (BGE-small 384d) $\to$ Inserts into FAISS vector index $\to$ Updates status to `processed` (ready).
- **Response (201 Created):**
  ```json
  {
    "id": "e7b0c842-9a3e-4d51-8239-182391024abc",
    "title": "Clinical_Trial_Report.pdf",
    "filename": "Clinical_Trial_Report.pdf",
    "page_count": 12,
    "status": "processed",
    "error_message": null,
    "created_at": "2026-11-28T12:00:00Z"
  }
  ```
- **Error Responses:**
  - `400 Bad Request`: Invalid file format or non-PDF binary (`INVALID_FILE_TYPE`).
  - `413 Payload Too Large`: File exceeds 50MB limit (`FILE_TOO_LARGE`).
  - `500 Internal Server Error`: Extraction or indexing failure.

---

### B. List Documents
- **Endpoint:** `GET /api/v1/documents`
- **Query Parameters:**
  - `offset` (int, default: 0): Pagination offset.
  - `limit` (int, default: 20, max: 100): Page size.
- **Response (200 OK):**
  ```json
  {
    "items": [
      {
        "id": "e7b0c842-9a3e-4d51-8239-182391024abc",
        "title": "Clinical_Trial_Report.pdf",
        "filename": "Clinical_Trial_Report.pdf",
        "page_count": 12,
        "status": "processed",
        "error_message": null,
        "created_at": "2026-11-28T12:00:00Z"
      }
    ],
    "total": 1,
    "offset": 0,
    "limit": 20
  }
  ```

---

### C. Get Document Detail
- **Endpoint:** `GET /api/v1/documents/{document_id}`
- **Response (200 OK):**
  ```json
  {
    "id": "e7b0c842-9a3e-4d51-8239-182391024abc",
    "title": "Clinical_Trial_Report.pdf",
    "filename": "Clinical_Trial_Report.pdf",
    "page_count": 12,
    "status": "processed",
    "created_at": "2026-11-28T12:00:00Z",
    "pages": [
      {
        "page_number": 1,
        "text_length": 1420
      }
    ]
  }
  ```

---

### D. Delete Document
- **Endpoint:** `DELETE /api/v1/documents/{document_id}`
- **Behavior:**
  Removes document from database (cascading to pages and chunks), deletes vectors from FAISS index and mappings, and deletes the PDF file from disk.
- **Response (204 No Content)**

---

### E. Rebuild FAISS Vector Index
- **Endpoint:** `POST /api/v1/documents/rebuild-index`
- **Behavior:**
  Clears the existing FAISS index and regenerates all vector embeddings from chunks stored in PostgreSQL, ensuring 100% database–vector store consistency.
- **Response (200 OK):**
  ```json
  {
    "status": "success",
    "message": "Successfully rebuilt FAISS index with 153 chunks.",
    "total_chunks": 153
  }
  ```

---

## 2. Query, Verification & Repair Endpoints

### A. Submit Question (RAG, Verification & Repair)
- **Endpoint:** `POST /api/v1/queries`
- **Content-Type:** `application/json`
- **Request Body:**
  ```json
  {
    "question": "What is the primary endpoint achieved by the drug?",
    "document_ids": [
      "e7b0c842-9a3e-4d51-8239-182391024abc"
    ],
    "mode": "full",
    "top_k": 5
  }
  ```
- **Modes Supported:**
  - `baseline`: Standard unverified RAG (retrieval + draft synthesis).
  - `full`: Complete 6-stage pipeline (retrieval $\to$ draft $\to$ claim decomposition $\to$ DeBERTa NLI verification $\to$ bounded hallucination repair $\to$ certified answer synthesis).
- **Response (200 OK):**
  ```json
  {
    "query_id": "8f1a2b3c-4d5e-6f7a-8b9c-0d1e2f3a4b5c",
    "mode": "full",
    "question": "What is the primary endpoint achieved by the drug?",
    "draft_answer": "The drug achieved a 74.2% reduction in symptoms across 500 patients.",
    "final_answer": "The drug achieved a 74.2% reduction in symptoms across 500 patients. [Page 4]",
    "claims": [
      {
        "claim_id": "claim-0",
        "claim_order": 0,
        "original_claim_text": "The drug achieved a 74.2% reduction in symptoms across 500 patients.",
        "current_claim_text": "The drug achieved a 74.2% reduction in symptoms across 500 patients.",
        "original_verification_result": {
          "claim_id": "claim-0",
          "claim_text": "The drug achieved a 74.2% reduction in symptoms across 500 patients.",
          "status": "SUPPORTED",
          "entailment_score": 0.94,
          "contradiction_score": 0.02,
          "neutral_score": 0.04,
          "evidence": [
            {
              "chunk_id": "c1a2b3c4-...",
              "document_id": "e7b0c842-...",
              "page_number": 4,
              "text": "...primary endpoint was achieved with a 74.2% reduction in clinical symptoms in n=500 subjects...",
              "score": 0.88
            }
          ],
          "model_name": "cross-encoder/nli-deberta-v3-small"
        },
        "repair_history": [],
        "final_verification_result": {
          "claim_id": "claim-0",
          "claim_text": "The drug achieved a 74.2% reduction in symptoms across 500 patients.",
          "status": "SUPPORTED",
          "entailment_score": 0.94,
          "contradiction_score": 0.02,
          "neutral_score": 0.04,
          "evidence": [...],
          "model_name": "cross-encoder/nli-deberta-v3-small"
        },
        "repair_status": "NOT_REQUIRED"
      }
    ],
    "used_chunk_ids": [
      "c1a2b3c4-d5e6-7a8b-9c0d-1e2f3a4b5c6d"
    ],
    "model_name": "qwen3:4b-instruct"
  }
  ```

---

### B. Query History
- **Endpoint:** `GET /api/v1/queries/history`
- **Query Parameters:**
  - `offset` (int, default: 0)
  - `limit` (int, default: 20)
- **Response (200 OK):**
  ```json
  {
    "items": [
      {
        "query_id": "8f1a2b3c-4d5e-6f7a-8b9c-0d1e2f3a4b5c",
        "question": "What is the primary endpoint achieved by the drug?",
        "mode": "full",
        "draft_answer": "The drug achieved a 74.2% reduction...",
        "final_answer": "The drug achieved a 74.2% reduction... [Page 4]",
        "claim_count": 1,
        "created_at": "2026-11-28T12:05:00Z",
        "document_ids": [
          "e7b0c842-9a3e-4d51-8239-182391024abc"
        ]
      }
    ],
    "total": 1,
    "offset": 0,
    "limit": 20
  }
  ```

---

## 3. Evaluation & Metrics Endpoints

### A. Evaluation Metrics Summary
- **Endpoint:** `GET /api/v1/evaluation/metrics`
- **Response (200 OK):** Returns summary statistics from Milestone 9B paired benchmark runs (Contradiction reduction %, Precision, Latency overhead).

### B. Evaluation Itemized Summary
- **Endpoint:** `GET /api/v1/evaluation/summary`
- **Response (200 OK):** Returns question-by-question comparative answers and latencies.

---

## 4. Diagnostics Endpoints

### A. Application Health
- **Endpoint:** `GET /api/health`
- **Response:** `{"status": "ok", "version": "0.1.0", "environment": "development"}`

### B. System Readiness
- **Endpoint:** `GET /api/health/ready`
- **Response:**
  ```json
  {
    "status": "ready",
    "database": true,
    "ollama": true,
    "faiss_index": true
  }
  ```
