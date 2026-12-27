"""sync assistant_conversations, knowledge_documents, and knowledge_chunks with ORM models

Revision ID: f7a8b9c0d1e2
Revises: e6f7a8b9c0d1
Create Date: 2026-12-27 19:05:00.000000

Fixes production PostgreSQL HTTP 500 errors on both patient and doctor AI
assistant endpoints caused by baseline migration drift:
- assistant_conversations.role was NOT NULL with no default (absent from ORM)
- knowledge_documents missing category, version, is_active, deactivated_at, chunk_count
  (and source narrower than VARCHAR(500))
- knowledge_chunks missing char_start, char_end, chunk_metadata
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f7a8b9c0d1e2"
down_revision: Union[str, Sequence[str], None] = "e6f7a8b9c0d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _get_columns(table: str) -> dict[str, dict]:
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return {}
    return {col["name"]: col for col in inspector.get_columns(table)}


def upgrade() -> None:
    """Align assistant and knowledge tables safely without destroying existing rows."""
    # 1. assistant_conversations: make legacy `role` column nullable with a default
    #    so ORM inserts omitting `role` succeed on PostgreSQL.
    conv_cols = _get_columns("assistant_conversations")
    if "role" in conv_cols and not conv_cols["role"].get("nullable", True):
        with op.batch_alter_table("assistant_conversations", schema=None) as batch_op:
            batch_op.alter_column(
                "role",
                existing_type=sa.String(20),
                nullable=True,
                server_default="user",
            )

    # 2. knowledge_documents: add columns required by KnowledgeDocument ORM model
    doc_cols = _get_columns("knowledge_documents")
    if doc_cols:
        with op.batch_alter_table("knowledge_documents", schema=None) as batch_op:
            if "category" not in doc_cols:
                batch_op.add_column(
                    sa.Column(
                        "category",
                        sa.String(100),
                        nullable=False,
                        server_default="general",
                    )
                )
            if "version" not in doc_cols:
                batch_op.add_column(
                    sa.Column(
                        "version",
                        sa.Integer(),
                        nullable=False,
                        server_default="1",
                    )
                )
            if "is_active" not in doc_cols:
                batch_op.add_column(
                    sa.Column(
                        "is_active",
                        sa.Boolean(),
                        nullable=False,
                        server_default=sa.text("true"),
                    )
                )
            if "deactivated_at" not in doc_cols:
                batch_op.add_column(
                    sa.Column(
                        "deactivated_at",
                        sa.DateTime(timezone=True),
                        nullable=True,
                    )
                )
            if "chunk_count" not in doc_cols:
                batch_op.add_column(
                    sa.Column(
                        "chunk_count",
                        sa.Integer(),
                        nullable=False,
                        server_default="0",
                    )
                )
            if "source" in doc_cols:
                src_len = getattr(doc_cols["source"].get("type"), "length", None)
                if src_len is not None and src_len < 500:
                    batch_op.alter_column(
                        "source",
                        existing_type=sa.String(src_len),
                        type_=sa.String(500),
                        existing_nullable=bool(doc_cols["source"].get("nullable", False)),
                    )

    # 3. knowledge_chunks: add columns required by KnowledgeChunk ORM model
    chunk_cols = _get_columns("knowledge_chunks")
    if chunk_cols:
        with op.batch_alter_table("knowledge_chunks", schema=None) as batch_op:
            if "char_start" not in chunk_cols:
                batch_op.add_column(
                    sa.Column(
                        "char_start",
                        sa.Integer(),
                        nullable=False,
                        server_default="0",
                    )
                )
            if "char_end" not in chunk_cols:
                batch_op.add_column(
                    sa.Column(
                        "char_end",
                        sa.Integer(),
                        nullable=False,
                        server_default="0",
                    )
                )
            if "chunk_metadata" not in chunk_cols:
                batch_op.add_column(
                    sa.Column(
                        "chunk_metadata",
                        sa.JSON(),
                        nullable=True,
                    )
                )


def downgrade() -> None:
    """Safely remove only columns added by this migration if present.

    Leaves assistant_conversations.role nullable so downgrade cannot fail when
    conversations created after upgrade have NULL in `role`.
    """
    chunk_cols = _get_columns("knowledge_chunks")
    if chunk_cols:
        with op.batch_alter_table("knowledge_chunks", schema=None) as batch_op:
            for col in ("chunk_metadata", "char_end", "char_start"):
                if col in chunk_cols:
                    batch_op.drop_column(col)

    doc_cols = _get_columns("knowledge_documents")
    if doc_cols:
        with op.batch_alter_table("knowledge_documents", schema=None) as batch_op:
            for col in ("chunk_count", "deactivated_at", "is_active", "version", "category"):
                if col in doc_cols:
                    batch_op.drop_column(col)
