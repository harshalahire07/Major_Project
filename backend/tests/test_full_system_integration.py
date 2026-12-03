from __future__ import annotations

import uuid
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.core.model_registry import ModelRegistry
from app.services.retrieval.service import RetrievalService
from app.services.retrieval.base import RetrievalResult
from app.models.document import Chunk, Document, Page
from app.models.query import QueryRecord, AnswerRecord, ClaimRecord
from app.api.schemas.claim import Claim, ClaimSet
from app.api.schemas.verification import VerificationResult, VerificationResultSet


@pytest.mark.asyncio
async def test_model_registry_singleton():
    """Verify ModelRegistry singletons return identical instances across calls."""
    emb1 = ModelRegistry.get_embedding_provider()
    emb2 = ModelRegistry.get_embedding_provider()
    assert emb1 is emb2

    ret1 = ModelRegistry.get_retriever()
    ret2 = ModelRegistry.get_retriever()
    assert ret1 is ret2

    llm1 = ModelRegistry.get_llm_provider()
    llm2 = ModelRegistry.get_llm_provider()
    assert llm1 is llm2


@pytest.mark.asyncio
async def test_multi_document_filtering():
    """Verify multi-document retrieval filter properly restricts candidates to the specified set."""
    mock_session = AsyncMock()
    mock_retriever = MagicMock()
    mock_embedding = MagicMock()
    mock_embedding.embed_text.return_value = [0.1] * 384

    doc_a = uuid.uuid4()
    doc_b = uuid.uuid4()
    doc_c = uuid.uuid4()

    chunk_a = Chunk(id=uuid.uuid4(), document_id=doc_a, page_start=1, page_end=1, chunk_index=0, text_content="Alpha evidence", text_length=14)
    chunk_b = Chunk(id=uuid.uuid4(), document_id=doc_b, page_start=2, page_end=2, chunk_index=1, text_content="Beta evidence", text_length=13)
    chunk_c = Chunk(id=uuid.uuid4(), document_id=doc_c, page_start=3, page_end=3, chunk_index=2, text_content="Gamma evidence", text_length=14)

    mock_retriever.search.return_value = [
        (chunk_a.id, 0.95),
        (chunk_b.id, 0.90),
        (chunk_c.id, 0.85),
    ]

    service = RetrievalService(
        session=mock_session,
        embedding_provider=mock_embedding,
        retrieval_provider=mock_retriever,
    )
    service._chunk_repo = AsyncMock()
    service._chunk_repo.get_chunks_by_ids.return_value = [chunk_a, chunk_b, chunk_c]

    # Test 1: Filter to doc_a and doc_b only
    results_ab = await service.search(query="test", top_k=5, document_ids=[doc_a, doc_b])
    retrieved_docs = {r.document_id for r in results_ab}
    assert retrieved_docs == {doc_a, doc_b}
    assert doc_c not in retrieved_docs
    assert len(results_ab) == 2

    # Test 2: Filter to doc_c only
    results_c = await service.search(query="test", top_k=5, document_ids=[doc_c])
    assert len(results_c) == 1
    assert results_c[0].document_id == doc_c

    # Test 3: Unconstrained (no filter)
    results_all = await service.search(query="test", top_k=5, document_ids=None)
    assert len(results_all) == 3


@pytest.mark.asyncio
async def test_faiss_retriever_remove_and_clear():
    """Verify vector deletion and index clearing in FAISSRetriever."""
    from app.services.retrieval.faiss_retriever import FAISSRetriever
    import tempfile
    import os

    with tempfile.TemporaryDirectory() as tmpdir:
        index_path = os.path.join(tmpdir, "test.faiss")
        mapping_path = os.path.join(tmpdir, "test_mapping.json")

        retriever = FAISSRetriever(dimension=4, index_path=index_path, mapping_path=mapping_path)

        c1 = uuid.uuid4()
        c2 = uuid.uuid4()
        retriever.add_chunks([
            (c1, [1.0, 0.0, 0.0, 0.0]),
            (c2, [0.0, 1.0, 0.0, 0.0]),
        ])
        assert retriever.index.ntotal == 2

        # Remove c1
        removed = retriever.remove_chunks_by_ids([c1])
        assert removed == 1
        assert retriever.index.ntotal == 1

        # Clear index
        retriever.clear()
        assert retriever.index.ntotal == 0


@pytest.mark.asyncio
async def test_query_persistence_models():
    """Verify QueryRecord and related database models construct correctly."""
    q_id = uuid.uuid4()
    q = QueryRecord(
        id=q_id,
        question="What is the test parameter?",
        mode="full",
        status="completed",
        top_k=5,
    )
    ans = AnswerRecord(
        query_id=q_id,
        draft_answer="Draft statement.",
        final_answer="Final statement.",
        model_name="qwen3:4b-instruct",
        token_count=42,
    )
    claim = ClaimRecord(
        answer_id=ans.id,
        claim_id="claim-0",
        claim_order=0,
        original_text="Draft statement.",
        current_text="Final statement.",
        initial_status="SUPPORTED",
        final_status="SUPPORTED",
        repair_status="NOT_REQUIRED",
    )
    assert q.question == "What is the test parameter?"
    assert ans.final_answer == "Final statement."
    assert claim.final_status == "SUPPORTED"
