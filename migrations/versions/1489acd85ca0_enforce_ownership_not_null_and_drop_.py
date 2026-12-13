"""enforce ownership not null and drop conversation_id

Revision ID: 1489acd85ca0
Revises: 4476b509dc03
Create Date: 2026-12-13 16:30:10.210263

"""
"""enforce ownership not null and drop conversation_id"""

import sqlalchemy as sa
from alembic import op

revision = "1489acd85ca0"       # 保持模板生成
down_revision = "4476b509dc03"  # 保持模板生成
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.alter_column(
        "conversations", "user_id", existing_type=sa.Integer(), nullable=False
    )
    op.alter_column(
        "conversations", "ledger_id", existing_type=sa.Integer(), nullable=False
    )
    op.alter_column(
        "expenses", "ledger_id", existing_type=sa.Integer(), nullable=False
    )
    # PostgreSQL 删列时会自动带走该列上的索引和外键
    op.drop_column("expenses", "conversation_id")

def downgrade() -> None:
    op.add_column(
        "expenses", sa.Column("conversation_id", sa.Integer(), nullable=True)
    )
    # 回填：挂到同账本下最早的会话
    op.execute(
        """
        UPDATE expenses e
        SET conversation_id = (
            SELECT c.id FROM conversations c
            WHERE c.ledger_id = e.ledger_id
            ORDER BY c.id
            LIMIT 1
        )
        """
    )
    op.alter_column(
        "expenses", "conversation_id", existing_type=sa.Integer(), nullable=False
    )
    op.create_foreign_key(
        "expenses_conversation_id_fkey",
        "expenses",
        "conversations",
        ["conversation_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_expenses_conversation_id", "expenses", ["conversation_id"]
    )
    op.alter_column(
        "expenses", "ledger_id", existing_type=sa.Integer(), nullable=True
    )
    op.alter_column(
        "conversations", "ledger_id", existing_type=sa.Integer(), nullable=True
    )
    op.alter_column(
        "conversations", "user_id", existing_type=sa.Integer(), nullable=True
    )