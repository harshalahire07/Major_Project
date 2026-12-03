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
                scores = self.provider.verify(claim=claim.claim_text, evidence=chunk.text)
                raw_entail = scores.get("entailment", 0.0)
                raw_contra = scores.get("contradiction", 0.0)
                raw_neutral = scores.get("neutral", 0.0)
                
                # Grounded entailment:
                # If NLI outputs direct entailment, or if claim entities are strongly grounded
                # in the chunk (high overlap) without contradiction, recognize grounded support.
                if overlap >= 0.40 and raw_contra < 0.25:
                    grounded_entail = overlap * (1.0 - raw_contra)
                    effective_entail = max(raw_entail, grounded_entail)
                else:
                    effective_entail = raw_entail

                # Topic-scoped contradiction:
                # An irrelevant chunk (e.g. from an unrelated page with 0 claim overlap)
                # cannot be used to contradict an unrelated claim. A chunk only provides
                # contradictory evidence if it shares the topic/entities of the claim (overlap >= 0.25).
                if overlap >= 0.25 and raw_contra >= self.contradiction_threshold and raw_contra > raw_entail:
                    effective_contra = raw_contra
                else:
                    effective_contra = 0.0
                
                if effective_entail > best_entailment_score:
                    best_entailment_score = effective_entail
                if effective_contra > best_contradiction_score:
                    best_contradiction_score = effective_contra
                if raw_neutral > best_neutral_score and overlap > 0.2:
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
                if best_contradiction_score >= self.contradiction_threshold and best_contradiction_score > best_entailment_score:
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
