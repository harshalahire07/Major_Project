from __future__ import annotations

import json
import csv
from pathlib import Path
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db_session
from app.models.document import Document, Chunk
from app.models.query import AnswerRecord, ClaimRecord, QueryRecord

router = APIRouter(prefix="/evaluation", tags=["Evaluation"])

ROOT_DIR = Path(__file__).resolve().parents[4]
EVAL_RESULTS_DIR = ROOT_DIR / "evaluation" / "results"

@router.get("/metrics")
async def get_evaluation_metrics():
    """Return the paired evaluation metrics computed during Phase 2."""
    metrics_file = EVAL_RESULTS_DIR / "metrics.json"
    if not metrics_file.exists():
        return JSONResponse(status_code=404, content={"error": "Metrics file not found"})
    try:
        data = json.loads(metrics_file.read_text(encoding="utf-8"))
        return data
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Failed to load metrics: {e}"})

@router.get("/summary")
async def get_evaluation_summary():
    """Return the paired comparison questions and answers from summary.csv."""
    summary_file = EVAL_RESULTS_DIR / "summary.csv"
    if not summary_file.exists():
        return JSONResponse(status_code=404, content={"error": "Summary file not found"})
    try:
        records = []
        with open(summary_file, mode="r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                records.append({
                    "question_id": row.get("question_id"),
                    "category": row.get("category"),
                    "baseline_latency": float(row.get("baseline_latency", 0)),
                    "full_latency": float(row.get("full_latency", 0)),
                    "baseline_answer": row.get("baseline_answer"),
                    "full_answer": row.get("full_answer"),
                })
        return {"items": records, "total": len(records)}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Failed to load summary: {e}"})


@router.get("/live")
async def get_live_evaluation(db: AsyncSession = Depends(get_db_session)):
    """Return real-time workspace evaluation telemetry computed directly from persisted DB records."""
    try:
        total_docs = (
            await db.execute(select(func.count(Document.id)).where(Document.status == "processed"))
        ).scalar_one()
        total_chunks = (await db.execute(select(func.count(Chunk.id)))).scalar_one()
        total_queries = (await db.execute(select(func.count(QueryRecord.id)))).scalar_one()

        claims = (await db.execute(select(ClaimRecord))).scalars().all()
        total_claims = len(claims)
        supported = sum(1 for c in claims if c.final_status == "SUPPORTED")
        contradicted = sum(1 for c in claims if c.final_status == "CONTRADICTED")
        unverifiable = sum(1 for c in claims if c.final_status == "UNVERIFIABLE")
        repaired = sum(1 for c in claims if c.repair_status == "REPAIRED")
        support_rate_pct = round((supported / total_claims) * 100, 1) if total_claims > 0 else 0.0

        avg_latency = (
            await db.execute(
                select(func.avg(QueryRecord.execution_time_sec)).where(
                    QueryRecord.execution_time_sec.is_not(None)
                )
            )
        ).scalar_one()

        recent_stmt = (
            select(QueryRecord)
            .options(selectinload(QueryRecord.answer).selectinload(AnswerRecord.claims))
            .order_by(QueryRecord.created_at.desc())
            .limit(6)
        )
        recent_rows = (await db.execute(recent_stmt)).scalars().all()

        recent_audits = []
        for q in recent_rows:
            q_claims = q.answer.claims if q.answer and q.answer.claims else []
            recent_audits.append({
                "query_id": str(q.id),
                "question": q.question,
                "mode": q.mode,
                "model_name": q.answer.model_name if q.answer else "unknown",
                "execution_time_sec": round(q.execution_time_sec, 2) if q.execution_time_sec is not None else None,
                "claim_count": len(q_claims),
                "supported_count": sum(1 for c in q_claims if c.final_status == "SUPPORTED"),
                "repaired_count": sum(1 for c in q_claims if c.repair_status == "REPAIRED"),
                "contradicted_count": sum(1 for c in q_claims if c.final_status == "CONTRADICTED"),
                "unverifiable_count": sum(1 for c in q_claims if c.final_status == "UNVERIFIABLE"),
                "created_at": q.created_at.isoformat() if q.created_at else None,
            })

        return {
            "total_documents": total_docs,
            "total_chunks": total_chunks,
            "total_queries": total_queries,
            "total_claims": total_claims,
            "supported_claims": supported,
            "contradicted_claims": contradicted,
            "unverifiable_claims": unverifiable,
            "repaired_claims": repaired,
            "support_rate_pct": support_rate_pct,
            "avg_latency_sec": round(float(avg_latency), 2) if avg_latency is not None else None,
            "recent_audits": recent_audits,
        }
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Failed to load live evaluation: {e}"})

