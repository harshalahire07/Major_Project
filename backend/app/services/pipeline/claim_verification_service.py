import logging
import re
import uuid
from typing import List, Optional

from app.api.schemas.claim import ClaimSet
from app.api.schemas.verification import VerificationResult, VerificationResultSet, VerificationStatus
from app.api.schemas.retrieval import RetrievalResultItem
from app.services.pipeline.verification_provider import VerificationProvider
from app.services.retrieval.service import RetrievalService
from app.core.config import settings

logger = logging.getLogger(__name__)

def _compute_claim_overlap(claim: str, text: str) -> float:
    """
    Computes lexical / entity overlap ratio between claim and evidence chunk,
    excluding common English stopwords.
    """
    stopwords = {
        'the', 'a', 'an', 'and', 'or', 'of', 'in', 'on', 'at', 'to', 'for', 'with',
        'by', 'from', 'was', 'were', 'is', 'are', 'be', 'been', 'being', 'that',
        'this', 'it', 'as', 'into', 'over', 'under', 'between'
    }
    claim_words = set(re.findall(r'\b[a-zA-Z0-9_-]+\b', claim.lower())) - stopwords
    if not claim_words:
        return 0.0
    text_words = set(re.findall(r'\b[a-zA-Z0-9_-]+\b', text.lower()))
    return len(claim_words & text_words) / len(claim_words)

def _extract_focused_windows(claim: str, chunk_text: str) -> List[str]:
    """
    For long multi-topic chunks, extracts the single best-matching sentence and
    best-matching 3-sentence window so cross-encoder NLI models stay within premise scope.
    Normalizes PDF soft line wraps before sentence splitting so wrapped sentences stay intact.
    """
    if len(chunk_text) <= 250:
        return []

    normalized_text = re.sub(r'\s*\n\s*', ' ', chunk_text)
    sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', normalized_text) if len(s.strip()) > 12]
    if len(sentences) <= 1:
        return []

    best_idx = max(range(len(sentences)), key=lambda i: _compute_claim_overlap(claim, sentences[i]))
    windows: List[str] = []

    single_sent = sentences[best_idx]
    if _compute_claim_overlap(claim, single_sent) > 0.0:
        windows.append(single_sent)

    if len(sentences) >= 2:
        start = max(0, best_idx - 1)
        end = min(len(sentences), best_idx + 2)
        tri_window = " ".join(sentences[start:end])
        if tri_window != single_sent and _compute_claim_overlap(claim, tri_window) > 0.0:
            windows.append(tri_window)

    return windows

class ClaimVerificationService:
    """
    Orchestrates claim-level evidence verification with NLI and groundedness validation.
    """
    def __init__(self, retrieval_service: RetrievalService, provider: VerificationProvider):
        self.retrieval_service = retrieval_service
        self.provider = provider
        
        self.entailment_threshold = settings.verification_entailment_threshold
        self.contradiction_threshold = settings.verification_contradiction_threshold
        self.top_k = settings.verification_top_k
        self.model_name = settings.verification_model_name
        
    async def verify_claims(
        self, 
        claim_set: ClaimSet, 
        document_ids: Optional[List[uuid.UUID]] = None
    ) -> VerificationResultSet:
        """
        Verify an ordered set of claims against the provided document scope (single or multi-document).
        """
        results = []
        for claim in claim_set.claims:
            # 1. Retrieve candidate evidence for the claim text scoped to document_ids
            candidates = await self.retrieval_service.search(
                query=claim.claim_text,
                top_k=self.top_k,
                document_ids=document_ids
            )
            
            if not candidates:
                results.append(VerificationResult(
                    claim_id=claim.claim_id,
                    claim_text=claim.claim_text,
                    status="UNVERIFIABLE",
                    model_name=self.model_name,
                    evidence=[]
                ))
                continue
                
            best_entailment_score = 0.0
            best_contradiction_score = 0.0
            best_neutral_score = 0.0
            
            # 2. Score each candidate
            evidence_items = []
            for chunk in candidates:
                overlap = _compute_claim_overlap(claim.claim_text, chunk.text)
                chunk_word_count = len(re.findall(r'\b\w+\b', chunk.text))
                scores = self.provider.verify(claim=claim.claim_text, evidence=chunk.text)
                raw_entail = scores.get("entailment", 0.0)
                raw_contra = scores.get("contradiction", 0.0)
                raw_neutral = scores.get("neutral", 0.0)

                best_win_overlap = overlap
                for window_text in _extract_focused_windows(claim.claim_text, chunk.text):
                    w_scores = self.provider.verify(claim=claim.claim_text, evidence=window_text)
                    raw_entail = max(raw_entail, w_scores.get("entailment", 0.0))
                    raw_contra = max(raw_contra, w_scores.get("contradiction", 0.0))
                    best_win_overlap = max(best_win_overlap, _compute_claim_overlap(claim.claim_text, window_text))

                # Grounded entailment only if local window strongly matches and no contradiction signal is present
                if best_win_overlap >= 0.75 and raw_entail >= 0.30 and raw_contra < 0.20:
                    grounded_entail = best_win_overlap * (1.0 - raw_contra)
                    effective_entail = max(raw_entail, grounded_entail)
                else:
                    effective_entail = raw_entail

                # Topic-scoped contradiction:
                # An irrelevant multi-sentence chunk (<20% overlap) cannot contradict an unrelated claim.
                is_topical_or_short = overlap >= 0.20 or chunk_word_count <= 5
                if is_topical_or_short and raw_contra >= self.contradiction_threshold and raw_contra > raw_entail:
                    effective_contra = raw_contra
                else:
                    effective_contra = 0.0
                
                if effective_entail > best_entailment_score:
                    best_entailment_score = effective_entail
                if effective_contra > best_contradiction_score:
                    best_contradiction_score = effective_contra
                if raw_neutral > best_neutral_score and (overlap > 0.2 or chunk_word_count <= 5):
                    best_neutral_score = raw_neutral
                    
                evidence_items.append(RetrievalResultItem(
                    chunk_id=chunk.chunk_id,
                    document_id=chunk.document_id,
                    page_number=chunk.page_number,
                    text=chunk.text,
                    score=round(max(chunk.score, overlap), 3)
                ))
                
            # Sort evidence items by score/relevance descending so the most grounded evidence is first
            evidence_items.sort(key=lambda x: x.score, reverse=True)

            # 3. Apply Thresholds
            status: VerificationStatus = "UNVERIFIABLE"
            
            if best_entailment_score >= self.entailment_threshold:
                if (
                    best_contradiction_score >= self.contradiction_threshold
                    and not (best_entailment_score >= 0.98 and best_entailment_score > best_contradiction_score)
                ):
                    status = "CONTRADICTED"
                else:
                    status = "SUPPORTED"
            elif best_contradiction_score >= self.contradiction_threshold:
                status = "CONTRADICTED"
            else:
                status = "UNVERIFIABLE"
                
            results.append(VerificationResult(
                claim_id=claim.claim_id,
                claim_text=claim.claim_text,
                status=status,
                entailment_score=round(best_entailment_score, 4),
                contradiction_score=round(best_contradiction_score, 4),
                neutral_score=round(best_neutral_score, 4),
                evidence=evidence_items,
                model_name=self.model_name
            ))
            
        return VerificationResultSet(results=results)
