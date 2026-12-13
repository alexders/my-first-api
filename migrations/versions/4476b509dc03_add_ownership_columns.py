"""add ownership columns

Revision ID: 4476b509dc03
Revises: f5ad26b7d518
Create Date: 2026-12-12 13:42:40.012858

"""
"""add ownership columns and backfill"""

import sqlalchemy as sa
from alembic import op

revision = "4476b509dc03"       # 保持模板生成的
down_revision = "f5ad26b7d518"  # 保持模板生成的
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.add_column("conversations", sa.Column("user_id", sa.Integer(), nullable=True))
    op.add_column("conversations", sa.Column("ledger_id", sa.Integer(), nullable=True))
    op.add_column("expenses", sa.Column("ledger_id", sa.Integer(), nullable=True))

    op.create_index("ix_conversations_user_id", "conversations", ["user_id"])
    op.create_index("ix_conversations_ledger_id", "conversations", ["ledger_id"])
    op.create_index("ix_expenses_ledger_id", "expenses", ["ledger_id"])

    op.create_foreign_key(
        "fk_conversations_user_id",
        "conversations",
        "users",
        ["user_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_conversations_ledger_id",
        "conversations",
        "ledgers",
        ["ledger_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_expenses_ledger_id",
        "expenses",
        "ledgers",
        ["ledger_id"],
        ["id"],
        ondelete="CASCADE",
    )

    # 回填：历史数据归给第一个用户和第一个账本
    conn = op.get_bind()
    user_id = conn.execute(
        sa.text("SELECT id FROM users ORDER BY id LIMIT 1")
    ).scalar()
    ledger_id = conn.execute(
        sa.text("SELECT id FROM ledgers ORDER BY id LIMIT 1")
    ).scalar()
    if user_id is None or ledger_id is None:
        raise RuntimeError("回填失败：users 或 ledgers 表为空，请先注册用户")

    conn.execute(
        sa.text(
            "UPDATE conversations SET user_id = :u, ledger_id = :l "
            "WHERE user_id IS NULL"
        ),
        {"u": user_id, "l": ledger_id},
    )
    conn.execute(
        sa.text(
            "UPDATE expenses e SET ledger_id = c.ledger_id "
            "FROM conversations c "
            "WHERE e.conversation_id = c.id AND e.ledger_id IS NULL"
        )
    )

def downgrade() -> None:
    op.drop_constraint("fk_expenses_ledger_id", "expenses", type_="foreignkey")
    op.drop_index("ix_expenses_ledger_id", table_name="expenses")
    op.drop_column("expenses", "ledger_id")

    op.drop_constraint(
        "fk_conversations_ledger_id", "conversations", type_="foreignkey"
    )
    op.drop_constraint(
        "fk_conversations_user_id", "conversations", type_="foreignkey"
    )
    op.drop_index("ix_conversations_ledger_id", table_name="conversations")
    op.drop_index("ix_conversations_user_id", table_name="conversations")
    op.drop_column("conversations", "ledger_id")
    op.drop_column("conversations", "user_id")