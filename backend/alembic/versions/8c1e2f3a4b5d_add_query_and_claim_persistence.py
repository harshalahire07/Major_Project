"""Add query, answer, claim, verification, evidence, and repair persistence

Revision ID: 8c1e2f3a4b5d
Revises: 7a0f8b1c4d92
Create Date: 2026-11-28 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '8c1e2f3a4b5d'
down_revision: Union[str, Sequence[str], None] = '7a0f8b1c4d92'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema to include query and claim persistence tables."""
    # 1. queries table
    op.create_table(
        'queries',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('question', sa.Text(), nullable=False),
        sa.Column('mode', sa.String(length=50), server_default='full', nullable=False),
        sa.Column('status', sa.String(length=50), server_default='completed', nullable=False),
        sa.Column('top_k', sa.Integer(), server_default='5', nullable=False),
        sa.Column('execution_time_sec', sa.Float(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_queries_created_at'), 'queries', ['created_at'], unique=False)

    # 2. query_documents table
    op.create_table(
        'query_documents',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('query_id', sa.UUID(), nullable=False),
        sa.Column('document_id', sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(['document_id'], ['documents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['query_id'], ['queries.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_query_documents_query_id'), 'query_documents', ['query_id'], unique=False)
    op.create_index(op.f('ix_query_documents_document_id'), 'query_documents', ['document_id'], unique=False)

    # 3. answers table
    op.create_table(
        'answers',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('query_id', sa.UUID(), nullable=False),
        sa.Column('draft_answer', sa.Text(), nullable=False),
        sa.Column('final_answer', sa.Text(), nullable=False),
        sa.Column('model_name', sa.String(length=100), nullable=False),
        sa.Column('token_count', sa.Integer(), nullable=True),
        sa.Column('citation_count', sa.Integer(), server_default='0', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['query_id'], ['queries.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('query_id', name='uix_answers_query_id')
    )
    op.create_index(op.f('ix_answers_query_id'), 'answers', ['query_id'], unique=True)

    # 4. claims table
    op.create_table(
        'claims',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('answer_id', sa.UUID(), nullable=False),
        sa.Column('claim_id', sa.String(length=50), nullable=False),
        sa.Column('claim_order', sa.Integer(), server_default='0', nullable=False),
        sa.Column('original_text', sa.Text(), nullable=False),
        sa.Column('current_text', sa.Text(), nullable=False),
        sa.Column('initial_status', sa.String(length=50), nullable=False),
        sa.Column('final_status', sa.String(length=50), nullable=False),
        sa.Column('repair_status', sa.String(length=50), server_default='NOT_REQUIRED', nullable=False),
        sa.Column('is_in_final_answer', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['answer_id'], ['answers.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_claims_answer_id'), 'claims', ['answer_id'], unique=False)

    # 5. claim_verifications table
    op.create_table(
        'claim_verifications',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('claim_id', sa.UUID(), nullable=False),
        sa.Column('stage', sa.String(length=50), server_default='initial', nullable=False),
        sa.Column('status', sa.String(length=50), nullable=False),
        sa.Column('entailment_score', sa.Float(), server_default='0.0', nullable=False),
        sa.Column('contradiction_score', sa.Float(), server_default='0.0', nullable=False),
        sa.Column('neutral_score', sa.Float(), server_default='0.0', nullable=False),
        sa.Column('model_name', sa.String(length=100), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['claim_id'], ['claims.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_claim_verifications_claim_id'), 'claim_verifications', ['claim_id'], unique=False)

    # 6. claim_evidence table
    op.create_table(
        'claim_evidence',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('claim_id', sa.UUID(), nullable=False),
        sa.Column('chunk_id', sa.UUID(), nullable=True),
        sa.Column('document_id', sa.UUID(), nullable=True),
        sa.Column('page_number', sa.Integer(), nullable=False),
        sa.Column('text_content', sa.Text(), nullable=False),
        sa.Column('similarity_score', sa.Float(), server_default='0.0', nullable=False),
        sa.Column('is_supporting', sa.Boolean(), server_default='true', nullable=False),
        sa.ForeignKeyConstraint(['claim_id'], ['claims.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_claim_evidence_claim_id'), 'claim_evidence', ['claim_id'], unique=False)

    # 7. repair_attempts table
    op.create_table(
        'repair_attempts',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('claim_id', sa.UUID(), nullable=False),
        sa.Column('iteration', sa.Integer(), nullable=False),
        sa.Column('original_text', sa.Text(), nullable=False),
        sa.Column('candidate_text', sa.Text(), nullable=False),
        sa.Column('status_after', sa.String(length=50), nullable=False),
        sa.Column('entailment_score', sa.Float(), server_default='0.0', nullable=False),
        sa.Column('contradiction_score', sa.Float(), server_default='0.0', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['claim_id'], ['claims.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_repair_attempts_claim_id'), 'repair_attempts', ['claim_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema: remove query persistence tables in reverse order."""
    op.drop_table('repair_attempts')
    op.drop_table('claim_evidence')
    op.drop_table('claim_verifications')
    op.drop_table('claims')
    op.drop_table('answers')
    op.drop_table('query_documents')
    op.drop_table('queries')
