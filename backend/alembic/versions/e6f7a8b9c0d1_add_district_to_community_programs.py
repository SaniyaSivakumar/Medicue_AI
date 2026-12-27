"""add nullable district column to community_programs

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-12-27 16:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "e6f7a8b9c0d1"
down_revision: Union[str, Sequence[str], None] = "d5e6f7a8b9c0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _column_names(table: str) -> set[str]:
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {col["name"] for col in inspector.get_columns(table)}


def _index_names(table: str) -> set[str]:
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {idx["name"] for idx in inspector.get_indexes(table)}


def upgrade() -> None:
    """Add nullable indexed district column to community_programs safely."""
    existing_cols = _column_names("community_programs")
    if not existing_cols:
        return

    existing_indexes = _index_names("community_programs")
    with op.batch_alter_table("community_programs", schema=None) as batch_op:
        if "district" not in existing_cols:
            batch_op.add_column(sa.Column("district", sa.String(100), nullable=True))
        if "ix_community_programs_district" not in existing_indexes:
            batch_op.create_index(
                "ix_community_programs_district",
                ["district"],
                unique=False,
            )


def downgrade() -> None:
    """Drop district column and index if present."""
    existing_cols = _column_names("community_programs")
    if not existing_cols:
        return

    existing_indexes = _index_names("community_programs")
    with op.batch_alter_table("community_programs", schema=None) as batch_op:
        if "ix_community_programs_district" in existing_indexes:
            batch_op.drop_index("ix_community_programs_district")
        if "district" in existing_cols:
            batch_op.drop_column("district")
