"""llm_cache: stored answer-generation replies, scoped per user, with a TTL

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-02

The key is a hash that already includes the asking user, so there is no foreign key to users:
the table holds no user id and no prompt, only the reply text and the model name. No extra
index yet: the table is small, and lookups use the primary key.
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE llm_cache (
            key        text PRIMARY KEY,
            namespace  text NOT NULL CHECK (namespace IN ('live', 'eval')),
            response   jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE llm_cache")