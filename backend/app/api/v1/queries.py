from fastapi import APIRouter, Depends, Query as QueryParam, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
import logging
import uuid

from app.core.database import get_db_session
from app.core.config import settings
from app.core.model_registry import ModelRegistry
from app.api.schemas.retrieval import RetrievalQueryRequest, RetrievalQueryResponse, RetrievalResultItem
from app.api.schemas.query import QueryHistoryItem, QueryHistoryResponse, QueryRequest, QueryResponse
from app.services.retrieval.service import RetrievalService
from app.services.llm.ollama_provider import OllamaQwenProvider
from app.services.pipeline.verification_provider import NLIVerificationProvider
from app.services.pipeline.rag_service import RAGService
from app.services.pipeline.claim_decomposition_service import ClaimDecompositionService
from app.services.pipeline.claim_decomposer import LLMClaimDecomposer
from app.services.pipeline.claim_verification_service import ClaimVerificationService
from app.services.pipeline.claim_repair_service import ClaimRepairService
from app.services.pipeline.repair_provider import LLMRepairProvider
from app.services.pipeline.pipeline_orchestrator import PipelineOrchestrator

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/retrieve", response_model=RetrievalQueryResponse, status_code=status.HTTP_200_OK)
async def retrieve_chunks(
    request: RetrievalQueryRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Retrieve relevant chunks for a given query.
    """
    if not request.query.strip():
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"error": {"code": "INVALID_QUERY", "message": "Query cannot be empty or whitespace only."}},
        )

    top_k = request.top_k if request.top_k is not None else settings.retrieval_top_k

    if top_k <= 0:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"error": {"code": "INVALID_TOP_K", "message": "top_k must be greater than 0."}},
        )

    try:
        retrieval_service = RetrievalService(session=db)
        results = await retrieval_service.search(
            query=request.query.strip(),
            top_k=top_k,
            document_id=request.document_id,
        )

        items = [
            RetrievalResultItem(
                chunk_id=res.chunk_id,
                document_id=res.document_id,
                page_number=res.page_number,
                text=res.text,
                score=res.score,
            )
            for res in results
        ]

        return RetrievalQueryResponse(results=items)

    except Exception as e:
        logger.error("Retrieval failed: %s", e)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"error": {"code": "RETRIEVAL_FAILED", "message": "An error occurred during retrieval."}},
        )


@router.post("", response_model=QueryResponse, status_code=status.HTTP_200_OK)
async def submit_query(
    request: QueryRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Submit a question against one or more uploaded documents.
    Executes the M8 Pipeline (baseline or full mode).
    Reuses model singletons from ModelRegistry.
    Persists query results and claim audits to the database.
    """
    if not request.question.strip():
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"error": {"code": "INVALID_QUERY", "message": "Question cannot be empty or whitespace only."}},
        )

    if not request.document_ids:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"error": {"code": "INVALID_QUERY", "message": "At least one document_id is required."}},
        )

    try:
        from app.services.pipeline.rag_service import RAGService
        from app.services.pipeline.claim_decomposition_service import ClaimDecompositionService
        from app.services.pipeline.claim_decomposer import LLMClaimDecomposer
        from app.services.pipeline.claim_verification_service import ClaimVerificationService
        from app.services.pipeline.claim_repair_service import ClaimRepairService
        from app.services.pipeline.repair_provider import LLMRepairProvider
        from app.services.pipeline.pipeline_orchestrator import PipelineOrchestrator

        # 1. Use singleton providers
        llm_provider = OllamaQwenProvider() if "OllamaQwenProvider" in globals() else ModelRegistry.get_llm_provider()
        retrieval_service = RetrievalService(session=db)

        # Check LLM availability before proceeding
        if not await llm_provider.is_available():
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={"error": {"code": "LLM_UNAVAILABLE", "message": "The generation model is currently unavailable."}},
            )

        rag_service = RAGService(retrieval_service=retrieval_service, llm_provider=llm_provider)
        
        decomposition_service = None
        verification_service = None
        repair_service = None
        
        if request.mode == "full":
            # M5: Decomposition
            decomposer = LLMClaimDecomposer(llm_provider=llm_provider)
            decomposition_service = ClaimDecompositionService(decomposer=decomposer)
            
            # M6: Verification (Singleton DeBERTa provider)
            verification_provider = ModelRegistry.get_verification_provider()
            verification_service = ClaimVerificationService(
                retrieval_service=retrieval_service, 
                provider=verification_provider
            )
            
            # M7: Repair
            repair_provider = LLMRepairProvider(llm_provider=llm_provider)
            repair_service = ClaimRepairService(
                repair_provider=repair_provider,
                verification_service=verification_service,
                retrieval_service=retrieval_service
            )

        orchestrator = PipelineOrchestrator(
            rag_service=rag_service,
            decomposition_service=decomposition_service,
            verification_service=verification_service,
            repair_service=repair_service
        )

        # Execute query and measure latency
        import time
        t_start = time.perf_counter()
        response = await orchestrator.execute_query(request)
        execution_time_sec = round(time.perf_counter() - t_start, 3)

        # Persist query and claims to database
        try:
            from app.repositories.query import QueryRepository
            query_repo = QueryRepository(db)

            claims_data = []
            if hasattr(response, "claims") and response.claims:
                for c in response.claims:
                    ovr = getattr(c, "original_verification_result", None)
                    fvr = getattr(c, "final_verification_result", None)
                    c_dict = {
                        "claim_id": str(getattr(c, "claim_id", "")),
                        "original_claim_text": getattr(c, "original_claim_text", ""),
                        "current_claim_text": getattr(c, "current_claim_text", ""),
                        "initial_status": getattr(ovr, "status", "UNVERIFIABLE") if ovr else "UNVERIFIABLE",
                        "final_status": getattr(fvr, "status", "UNVERIFIABLE") if fvr else "UNVERIFIABLE",
                        "repair_status": getattr(c, "repair_status", "NOT_REQUIRED"),
                        "original_verification_result": ovr,
                        "evidence": getattr(fvr, "evidence", []) if fvr else [],
                        "repair_history": getattr(c, "repair_history", []),
                    }
                    claims_data.append(c_dict)

            await query_repo.save_query_execution(
                question=request.question,
                mode=request.mode,
                document_ids=request.document_ids,
                draft_answer=response.draft_answer or "",
                final_answer=response.final_answer or response.draft_answer or "",
                model_name=getattr(response, "model_name", settings.llm_model_name),
                citation_count=len(getattr(response, "used_chunk_ids", [])),
                execution_time_sec=execution_time_sec,
                claims_data=claims_data,
            )
        except Exception as persist_err:
            logger.warning("Could not persist query to DB: %s", persist_err)

        return response

    except Exception as e:
        logger.exception("Query pipeline failed: %s", e)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"error": {"code": "GENERATION_FAILED", "message": "An error occurred during query processing."}},
        )


@router.get("/history", response_model=QueryHistoryResponse, status_code=status.HTTP_200_OK)
async def get_query_history(
    offset: int = QueryParam(default=0, ge=0),
    limit: int = QueryParam(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Retrieve paginated history of past queries and verified answers.
    """
    try:
        from app.repositories.query import QueryRepository
        repo = QueryRepository(db)
        records, total = await repo.list_queries(offset=offset, limit=limit)

        items = []
        for r in records:
            claim_count = len(r.answer.claims) if r.answer and r.answer.claims else 0
            doc_ids = [link.document_id for link in r.document_links]
            items.append(
                QueryHistoryItem(
                    query_id=r.id,
                    question=r.question,
                    mode=r.mode,
                    draft_answer=r.answer.draft_answer if r.answer else "",
                    final_answer=r.answer.final_answer if r.answer else "",
                    claim_count=claim_count,
                    created_at=r.created_at,
                    document_ids=doc_ids,
                )
            )

        return QueryHistoryResponse(
            items=items,
            total=total,
            offset=offset,
            limit=limit,
        )
    except Exception as e:
        logger.error("Failed to fetch query history: %s", e)
        return QueryHistoryResponse(items=[], total=0, offset=offset, limit=limit)
