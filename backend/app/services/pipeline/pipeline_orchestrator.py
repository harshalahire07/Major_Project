import logging
import re
import uuid
from typing import List, Optional

from app.api.schemas.claim import Claim, ClaimSet
from app.api.schemas.query import QueryRequest, QueryResponse
from app.api.schemas.repair import FinalClaimState
from app.services.pipeline.rag_service import RAGService
from app.services.pipeline.claim_decomposition_service import ClaimDecompositionService
from app.services.pipeline.claim_verification_service import ClaimVerificationService
from app.services.pipeline.claim_repair_service import ClaimRepairService

logger = logging.getLogger(__name__)

_QUESTION_OR_COMMAND_STARTERS = {
    "who", "what", "what's", "when", "where", "why", "how", "how's", "which", "whom", "whose",
    "is", "are", "was", "were", "do", "does", "did", "can", "could", "will", "would", "should",
    "may", "might", "explain", "describe", "summarize", "summarise", "list", "tell", "give",
    "define", "compare", "outline", "name", "state", "identify", "find", "show", "discuss",
    "analyze", "analyse", "elaborate", "mention", "provide", "write", "detail", "overview",
}

def _extract_direct_claim(text: str) -> Optional[str]:
    """
    Detects whether user input is a declarative statement/claim (or explicit 'verify:' request)
    rather than a question, and returns the cleaned statement text if so.
    """
    cleaned = text.strip()
    if not cleaned:
        return None

    lowered = cleaned.lower()
    for prefix in ("verify:", "verify statement:", "claim:", "fact-check:", "fact check:", "check:", "verify that ", "check that "):
        if lowered.startswith(prefix):
            stripped = cleaned[len(prefix):].strip()
            return stripped if stripped else None

    # Any question mark indicates a question
    if "?" in cleaned:
        return None

    words = re.findall(r"[A-Za-z0-9'_-]+", cleaned)
    if len(words) < 4:
        return None

    first_word = words[0].lower()
    if first_word in _QUESTION_OR_COMMAND_STARTERS:
        return None

    return cleaned

def _sentence_split_claims(text: str) -> ClaimSet:
    raw_sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', text.strip()) if len(s.strip()) > 3]
    if not raw_sentences and text.strip():
        raw_sentences = [text.strip()]
    claims = [
        Claim(claim_id=uuid.uuid4(), claim_order=idx + 1, claim_text=s)
        for idx, s in enumerate(raw_sentences)
    ]
    return ClaimSet(claims=claims)

class PipelineOrchestrator:
    """
    Integrates M4 RAG -> M5 Decomposition -> M6 Verification -> M7 Repair -> Final Assembly.
    Supports both natural-language questions and direct statement/claim verification.
    """
    def __init__(
        self,
        rag_service: RAGService,
        decomposition_service: Optional[ClaimDecompositionService] = None,
        verification_service: Optional[ClaimVerificationService] = None,
        repair_service: Optional[ClaimRepairService] = None
    ):
        self.rag_service = rag_service
        self.decomposition_service = decomposition_service
        self.verification_service = verification_service
        self.repair_service = repair_service

    async def execute_query(self, request: QueryRequest) -> QueryResponse:
        """
        Executes the query processing pipeline based on requested mode.
        """
        query_id = uuid.uuid4()
        mode = request.mode
        direct_claim = _extract_direct_claim(request.question)
        
        # M4: RAG Baseline (Always runs)
        logger.info(f"[{query_id}] Executing M4 RAG generation.")
        rag_response = await self.rag_service.generate_answer(
            query=request.question,
            document_ids=request.document_ids,
            top_k=request.top_k
        )
        
        used_chunk_ids = [ev.chunk_id for ev in rag_response.used_evidence]
        
        # Baseline Mode
        if mode == "baseline":
            return QueryResponse(
                query_id=query_id,
                mode=mode,
                question=request.question,
                draft_answer=rag_response.draft_answer,
                final_answer=rag_response.draft_answer,
                claims=None,
                used_chunk_ids=used_chunk_ids,
                model_name=rag_response.model_name
            )
            
        # Full Mode
        logger.info(f"[{query_id}] Executing M5 Claim Decomposition.")
        if direct_claim:
            # Verify the user's explicit declarative statement(s) verbatim without LLM mangling
            claim_set = _sentence_split_claims(direct_claim)
        else:
            try:
                claim_set = await self.decomposition_service.decompose_answer(rag_response.draft_answer)
            except Exception as decomp_err:
                logger.warning(f"[{query_id}] LLM decomposition fallback triggered: {decomp_err}")
                claim_set = _sentence_split_claims(rag_response.draft_answer)
        
        # If no claims decomposed, just return baseline behavior
        if not claim_set.claims:
            return QueryResponse(
                query_id=query_id,
                mode=mode,
                question=request.question,
                draft_answer=rag_response.draft_answer,
                final_answer=rag_response.draft_answer,
                claims=[],
                used_chunk_ids=used_chunk_ids,
                model_name=rag_response.model_name
            )
            
        logger.info(f"[{query_id}] Executing M6 Claim Verification.")
        verification_results = await self.verification_service.verify_claims(
            claim_set=claim_set,
            document_ids=request.document_ids
        )
        
        logger.info(f"[{query_id}] Executing M7 Claim Repair.")
        repair_results = await self.repair_service.process_claims(
            claim_set=claim_set,
            verification_results=verification_results,
            document_ids=request.document_ids
        )
        
        logger.info(f"[{query_id}] Assembling Final Answer.")
        if direct_claim:
            final_answer = self._assemble_statement_verification_answer(
                direct_claim=direct_claim,
                final_states=repair_results.final_states,
                draft_answer=rag_response.draft_answer,
            )
        else:
            final_answer = self._assemble_final_answer(
                repair_results.final_states,
                draft_answer=rag_response.draft_answer
            )
        
        return QueryResponse(
            query_id=query_id,
            mode=mode,
            question=request.question,
            draft_answer=rag_response.draft_answer,
            final_answer=final_answer,
            claims=repair_results.final_states,
            used_chunk_ids=used_chunk_ids,
            model_name=rag_response.model_name
        )

    def _assemble_statement_verification_answer(
        self,
        direct_claim: str,
        final_states: List[FinalClaimState],
        draft_answer: Optional[str] = None,
    ) -> str:
        """
        Formats a clear verification response when the user submits a statement/claim directly.
        """
        sorted_states = sorted(final_states, key=lambda s: s.claim_order)
        repaired_texts = [s.current_claim_text.strip() for s in sorted_states if s.repair_status == "REPAIRED"]
        supported_texts = [s.current_claim_text.strip() for s in sorted_states if s.final_verification_result.status == "SUPPORTED"]
        contradicted_count = sum(1 for s in sorted_states if s.final_verification_result.status == "CONTRADICTED")
        unverifiable_count = sum(1 for s in sorted_states if s.final_verification_result.status == "UNVERIFIABLE")

        lines = []
        if repaired_texts:
            lines.append("Statement Verdict: CONTRADICTED & REPAIRED")
            lines.append("Corrected Statement: " + " ".join(repaired_texts))
        elif contradicted_count > 0:
            lines.append("Statement Verdict: CONTRADICTED by the uploaded documents.")
        elif supported_texts and unverifiable_count == 0:
            lines.append("Statement Verdict: SUPPORTED by the uploaded documents.")
            lines.append("Verified Statement: " + " ".join(supported_texts))
        elif supported_texts:
            lines.append("Statement Verdict: PARTIALLY SUPPORTED")
            lines.append("Verified Parts: " + " ".join(supported_texts))
        else:
            lines.append(f'Statement Verdict: UNVERIFIABLE — Insufficient evidence to confirm "{direct_claim}".')

        if draft_answer and draft_answer.strip():
            lines.append("")
            lines.append("Document Evidence Summary:")
            lines.append(draft_answer.strip())

        return "\n".join(lines)
        
    def _assemble_final_answer(
        self,
        final_states: List[FinalClaimState],
        draft_answer: Optional[str] = None
    ) -> str:
        """
        Constructs the final answer from accepted claims (SUPPORTED or REPAIRED).
        Maintains order. If no claims are verified, falls back to the document-grounded draft answer.
        """
        # Sort by claim_order just in case
        sorted_states = sorted(final_states, key=lambda s: s.claim_order)
        
        accepted_texts = []
        for state in sorted_states:
            # We include it if it's considered valid
            if state.final_verification_result.status == "SUPPORTED":
                # Ensure it ends with punctuation if missing (basic normalization)
                text = state.current_claim_text.strip()
                if text and text[-1] not in ".!?":
                    text += "."
                accepted_texts.append(text)
                
        # If accepted claims exist, join them
        if accepted_texts:
            return " ".join(accepted_texts)
            
        # Fall back to the document draft answer so user sees the response in the chatbox
        if draft_answer and draft_answer.strip():
            return draft_answer.strip()
            
        return "No verifiable claims could be established from the provided documents."
