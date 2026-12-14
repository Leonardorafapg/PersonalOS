"""whatsapp uploads

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

import app.core.db

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

_ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "wa_files",
        sa.Column("id", _ID, autoincrement=True, nullable=False),
        sa.Column("user_id", _ID, nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("mimetype", sa.String(length=120), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", app.core.db.UTCDateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_wa_files_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_wa_files")),
    )
    op.create_index(op.f("ix_wa_files_user_id"), "wa_files", ["user_id"])
    op.create_index(op.f("ix_wa_files_created_at"), "wa_files", ["created_at"])


def downgrade() -> None:
    op.drop_table("wa_files")
