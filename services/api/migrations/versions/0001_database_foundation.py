"""Establish the database migration baseline.

Revision ID: 0001_database_foundation
Revises:
Create Date: 2026-08-24
"""

from collections.abc import Sequence

revision: str = "0001_database_foundation"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Establish a revision head before domain tables are introduced."""


def downgrade() -> None:
    """Return to the pre-migration application schema."""
