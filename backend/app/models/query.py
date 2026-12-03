from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class QueryRecord(Base):
    __tablename__ = "queries"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(String(50), nullable=False, default="full")  # "baseline" or "full"
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="completed")  # "completed", "failed"
    top_k: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    execution_time_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )

    answer: Mapped["AnswerRecord | None"] = relationship(
        "AnswerRecord", back_populates="query", uselist=False, cascade="all, delete-orphan"
    )
    document_links: Mapped[list["QueryDocumentLink"]] = relationship(
        "QueryDocumentLink", back_populates="query", cascade="all, delete-orphan"
    )


class QueryDocumentLink(Base):
    __tablename__ = "query_documents"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    query_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("queries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )

    query: Mapped["QueryRecord"] = relationship("QueryRecord", back_populates="document_links")


class AnswerRecord(Base):
    __tablename__ = "answers"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    query_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("queries.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    draft_answer: Mapped[str] = mapped_column(Text, nullable=False)
    final_answer: Mapped[str] = mapped_column(Text, nullable=False)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    token_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    citation_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    query: Mapped["QueryRecord"] = relationship("QueryRecord", back_populates="answer")
    claims: Mapped[list["ClaimRecord"]] = relationship(
        "ClaimRecord", back_populates="answer", cascade="all, delete-orphan", order_by="ClaimRecord.claim_order"
    )


class ClaimRecord(Base):
    __tablename__ = "claims"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    answer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("answers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    claim_id: Mapped[str] = mapped_column(String(50), nullable=False)  # e.g. "claim-0"
    claim_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    current_text: Mapped[str] = mapped_column(Text, nullable=False)
    initial_status: Mapped[str] = mapped_column(String(50), nullable=False)  # SUPPORTED, CONTRADICTED, UNVERIFIABLE
    final_status: Mapped[str] = mapped_column(String(50), nullable=False)  # SUPPORTED, CONTRADICTED, UNVERIFIABLE
    repair_status: Mapped[str] = mapped_column(String(50), nullable=False, default="NOT_REQUIRED")  # NOT_REQUIRED, REPAIRED, FLAGGED
    is_in_final_answer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    answer: Mapped["AnswerRecord"] = relationship("AnswerRecord", back_populates="claims")
    verification_results: Mapped[list["ClaimVerificationRecord"]] = relationship(
        "ClaimVerificationRecord", back_populates="claim", cascade="all, delete-orphan"
    )
    evidence_links: Mapped[list["ClaimEvidenceRecord"]] = relationship(
        "ClaimEvidenceRecord", back_populates="claim", cascade="all, delete-orphan"
    )
    repair_attempts: Mapped[list["RepairAttemptRecord"]] = relationship(
        "RepairAttemptRecord", back_populates="claim", cascade="all, delete-orphan", order_by="RepairAttemptRecord.iteration"
    )


class ClaimVerificationRecord(Base):
    __tablename__ = "claim_verifications"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    claim_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True
    )
    stage: Mapped[str] = mapped_column(String(50), nullable=False, default="initial")  # "initial", "post_repair"
    status: Mapped[str] = mapped_column(String(50), nullable=False)  # SUPPORTED, CONTRADICTED, UNVERIFIABLE
    entailment_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    contradiction_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    neutral_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    claim: Mapped["ClaimRecord"] = relationship("ClaimRecord", back_populates="verification_results")


class ClaimEvidenceRecord(Base):
    __tablename__ = "claim_evidence"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    claim_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    text_content: Mapped[str] = mapped_column(Text, nullable=False)
    similarity_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_supporting: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    claim: Mapped["ClaimRecord"] = relationship("ClaimRecord", back_populates="evidence_links")


class RepairAttemptRecord(Base):
    __tablename__ = "repair_attempts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    claim_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True
    )
    iteration: Mapped[int] = mapped_column(Integer, nullable=False)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    candidate_text: Mapped[str] = mapped_column(Text, nullable=False)
    status_after: Mapped[str] = mapped_column(String(50), nullable=False)
    entailment_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    contradiction_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    claim: Mapped["ClaimRecord"] = relationship("ClaimRecord", back_populates="repair_attempts")
