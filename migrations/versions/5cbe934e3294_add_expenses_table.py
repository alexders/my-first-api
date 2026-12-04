"""add expenses table

Revision ID: 5cbe934e3294
Revises: ca52e6499a91
Create Date: 2026-12-04 11:04:14.986601

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '5cbe934e3294'
down_revision: Union[str, Sequence[str], None] = 'ca52e6499a91'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('expenses',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('conversation_id', sa.Integer(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('category', sa.String(length=32), nullable=False),
    sa.Column('spent_at', sa.Date(), nullable=False),
    sa.Column('note', sa.String(length=200), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_expenses_conversation_id'), 'expenses', ['conversation_id'], unique=False)
    op.create_index(op.f('ix_expenses_spent_at'), 'expenses', ['spent_at'], unique=False)
    # LangGraph 的 checkpoint 表由 AsyncPostgresSaver.setup() 管理，不纳入 Alembic


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_expenses_spent_at'), table_name='expenses')
    op.drop_index(op.f('ix_expenses_conversation_id'), table_name='expenses')
    op.drop_table('expenses')
