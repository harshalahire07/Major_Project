from __future__ import annotations

import logging
import uuid
from typing import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.query import (
    AnswerRecord,
    ClaimEvidenceRecord,
    ClaimRecord,
    ClaimVerificationRecord,
    QueryDocumentLink,
    QueryRecord,
    RepairAttemptRecord,
)

logger = logging.getLogger(__name__)


class QueryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def save_query_execution(
        self,
        *,
        question: str,
        mode: str,
        document_ids: list[uuid.UUID],
        draft_answer: str,
        final_answer: str,
        model_name: str,
        token_count: int | None = None,
        citation_count: int = 0,
        execution_time_sec: float | None = None,
        claims_data: list[dict] | None = None,
    ) -> QueryRecord | None:
        """Persist a complete query execution with answer, claims, verification results, and repairs inside a nested transaction."""
        try:
            async with self.session.begin_nested():
                query_record = QueryRecord(
                    question=question,
                    mode=mode,
                    status="completed",
                    execution_time_sec=execution_time_sec,
                )
                self.session.add(query_record)
                await self.session.flush()

                # Link documents
                for doc_id in document_ids:
                    link = QueryDocumentLink(query_id=query_record.id, document_id=doc_id)
                    self.session.add(link)

                # Create Answer record
                answer_record = AnswerRecord(
                    query_id=query_record.id,
                    draft_answer=draft_answer,
                    final_answer=final_answer,
                    model_name=model_name,
                    token_count=token_count,
                    citation_count=citation_count,
                )
                self.session.add(answer_record)
                await self.session.flush()

                # Create Claims, Verifications, Evidence, and Repairs if provided
                if claims_data:
                    for idx, cdata in enumerate(claims_data):
                        claim_record = ClaimRecord(
                            answer_id=answer_record.id,
                            claim_id=cdata.get("claim_id", f"claim-{idx}"),
                            claim_order=idx,
                            original_text=cdata.get("original_claim_text", cdata.get("claim_text", "")),
                            current_text=cdata.get("current_claim_text", cdata.get("claim_text", "")),
                            initial_status=cdata.get("initial_status", cdata.get("status", "UNVERIFIABLE")),
                            final_status=cdata.get("final_status", cdata.get("status", "UNVERIFIABLE")),
                            repair_status=cdata.get("repair_status", "NOT_REQUIRED"),
                            is_in_final_answer=(cdata.get("final_status") == "SUPPORTED"),
                        )
                        self.session.add(claim_record)
                        await self.session.flush()

                        # Save initial verification
                        if "original_verification_result" in cdata and cdata["original_verification_result"]:
                            ovr = cdata["original_verification_result"]
                            scores = ovr.get("scores", {}) if isinstance(ovr, dict) else getattr(ovr, "scores", {})
                            v_record = ClaimVerificationRecord(
                                claim_id=claim_record.id,
                                stage="initial",
                                status=ovr.get("status", "UNVERIFIABLE") if isinstance(ovr, dict) else getattr(ovr, "status", "UNVERIFIABLE"),
                                entailment_score=scores.get("entailment", 0.0) if scores else 0.0,
                                contradiction_score=scores.get("contradiction", 0.0) if scores else 0.0,
                                neutral_score=scores.get("neutral", 0.0) if scores else 0.0,
                                model_name=ovr.get("model_name", "cross-encoder/nli-deberta-v3-small") if isinstance(ovr, dict) else getattr(ovr, "model_name", "cross-encoder/nli-deberta-v3-small"),
                            )
                            self.session.add(v_record)

                        # Save evidence items
                        evidence_list = cdata.get("evidence", [])
                        for ev in evidence_list:
                            ev_dict = ev if isinstance(ev, dict) else ev.__dict__ if hasattr(ev, "__dict__") else {}
                            ev_record = ClaimEvidenceRecord(
                                claim_id=claim_record.id,
                                chunk_id=ev_dict.get("chunk_id"),
                                document_id=ev_dict.get("document_id"),
                                page_number=ev_dict.get("page_number", 1),
                                text_content=ev_dict.get("text", ""),
                                similarity_score=ev_dict.get("score", 0.0),
                                is_supporting=True,
                            )
                            self.session.add(ev_record)

                        # Save repair history
                        repair_attempts = cdata.get("repair_history", [])
                        for attempt in repair_attempts:
                            att_dict = attempt if isinstance(attempt, dict) else attempt.__dict__ if hasattr(attempt, "__dict__") else {}
                            vr_after = att_dict.get("verification_after_repair", {})
                            vr_dict = vr_after if isinstance(vr_after, dict) else vr_after.__dict__ if hasattr(vr_after, "__dict__") else {}
                            att_record = RepairAttemptRecord(
                                claim_id=claim_record.id,
                                iteration=att_dict.get("iteration", 1),
                                original_text=att_dict.get("original_claim_text", ""),
                                candidate_text=att_dict.get("repaired_claim_text", ""),
                                status_after=vr_dict.get("status", "UNVERIFIABLE"),
                                entailment_score=vr_dict.get("scores", {}).get("entailment", 0.0) if isinstance(vr_dict.get("scores"), dict) else 0.0,
                                contradiction_score=vr_dict.get("scores", {}).get("contradiction", 0.0) if isinstance(vr_dict.get("scores"), dict) else 0.0,
                            )
                            self.session.add(att_record)

                return query_record
        except Exception as e:
            logger.warning("Could not persist query to DB (nested transaction rolled back): %s", e)
            return None

    async def list_queries(
        self, *, offset: int = 0, limit: int = 20
    ) -> tuple[Sequence[QueryRecord], int]:
        count_stmt = select(func.count()).select_from(QueryRecord)
        total = (await self.session.execute(count_stmt)).scalar_one()

        stmt = (
            select(QueryRecord)
            .options(
                selectinload(QueryRecord.answer).selectinload(AnswerRecord.claims),
                selectinload(QueryRecord.document_links),
            )
            .order_by(QueryRecord.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return result.scalars().all(), total

    async def get_query_by_id(self, query_id: uuid.UUID) -> QueryRecord | None:
        stmt = (
            select(QueryRecord)
            .where(QueryRecord.id == query_id)
            .options(
                selectinload(QueryRecord.answer)
                .selectinload(AnswerRecord.claims)
                .selectinload(ClaimRecord.verification_results),
                selectinload(QueryRecord.answer)
                .selectinload(AnswerRecord.claims)
                .selectinload(ClaimRecord.evidence_links),
                selectinload(QueryRecord.answer)
                .selectinload(AnswerRecord.claims)
                .selectinload(ClaimRecord.repair_attempts),
                selectinload(QueryRecord.document_links),
            )
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()
